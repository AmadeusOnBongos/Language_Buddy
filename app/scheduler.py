import asyncio
import logging
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from apscheduler.jobstores.base import JobLookupError
from telegram.ext import Application, ContextTypes, Job

from app.config import settings
from app.conversation import ConversationManager
from app.db import AnalyticsStore
from app.paths import data_path

logger = logging.getLogger(__name__)


def waking_window(when: datetime) -> tuple[datetime, datetime]:
    local = when.astimezone(ZoneInfo(settings.timezone))
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)
    opening = midnight + timedelta(hours=settings.schedule_start_hour)
    closing = midnight + timedelta(hours=settings.schedule_end_hour)
    return opening.astimezone(timezone.utc), closing.astimezone(timezone.utc)


def is_waking_hours(now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    opening, closing = waking_window(now)
    return opening <= now < closing


def add_waking_delay(earliest: datetime, delay: timedelta) -> datetime:
    """Spend the delay within local waking windows, returning a UTC instant."""
    cursor = earliest.astimezone(timezone.utc)
    zone = ZoneInfo(settings.timezone)
    while True:
        opening, closing = waking_window(cursor)
        cursor = max(cursor, opening)
        if cursor < closing:
            available = closing - cursor
            if delay < available:
                return cursor + delay
            delay -= available
        # Advance by a local calendar day, which need not be 24 hours long.
        local = cursor.astimezone(zone)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)
        cursor = (midnight + timedelta(days=1)).astimezone(timezone.utc)


def load_chat_id() -> int | None:
    try:
        with open(data_path("chat_id.txt")) as f:
            return int(f.read().strip())
    except (FileNotFoundError, ValueError):
        return None


def save_chat_id(chat_id: int):
    with open(data_path("chat_id.txt"), "w") as f:
        f.write(str(chat_id))


class ProactiveScheduler:
    def __init__(
        self, conversation: ConversationManager, analytics: AnalyticsStore | None
    ):
        self.conversation = conversation
        self.analytics = analytics
        self._job: Job | None = None
        self._lock = asyncio.Lock()

    def next_time(self, chat_id: int) -> datetime | None:
        if self._job is not None and self._job.chat_id == chat_id:
            return self._job.data
        return None

    def _remove_job(self) -> None:
        if self._job is None:
            return
        try:
            self._job.schedule_removal()
        except JobLookupError:
            # APScheduler already dequeued this one-shot callback.
            pass
        self._job = None

    async def _save(self, chat_id: int, when: datetime | None) -> None:
        if self.analytics:
            try:
                await self.analytics.set_next_proactive(chat_id, when)
            except Exception as exc:
                logger.warning("Could not save proactive schedule: %s", exc)

    async def cancel(self, chat_id: int) -> None:
        if chat_id != load_chat_id():
            return
        async with self._lock:
            self._remove_job()
            await self._save(chat_id, None)

    def _queue(self, app: Application, chat_id: int, when: datetime) -> None:
        self._job = app.job_queue.run_once(
            self._send,
            when,
            chat_id=chat_id,
            data=when,
            name="proactive_message",
            job_kwargs={"misfire_grace_time": None},
        )
        local = when.astimezone(ZoneInfo(settings.timezone))
        logger.info("Next proactive check-in: %s", local.isoformat())

    async def restore(self, app: Application) -> None:
        chat_id = load_chat_id()
        if not chat_id:
            logger.info("No chat_id saved — no proactive check-in scheduled")
            return
        when = None
        if self.analytics:
            try:
                when = await self.analytics.get_next_proactive(chat_id)
            except Exception as exc:
                logger.warning("Could not restore proactive schedule: %s", exc)
        if when and when > datetime.now(timezone.utc) and is_waking_hours(when):
            self._queue(app, chat_id, when)
        else:
            await self.plan(app, chat_id)

    async def plan(
        self,
        app: Application,
        chat_id: int,
        *,
        already_idle: bool = False,
        replacing: Job | None = None,
    ) -> None:
        async with self._lock:
            if chat_id != load_chat_id():
                return
            if replacing is not None and self._job is not replacing:
                return
            earliest = datetime.now(timezone.utc)
            if not already_idle:
                earliest += timedelta(minutes=settings.session_gap_minutes)
            delay_minutes = random.randint(
                settings.schedule_min_interval_minutes, settings.schedule_max_interval_minutes
            )
            delay = timedelta(minutes=delay_minutes)
            when = add_waking_delay(earliest, delay)
            self._remove_job()
            self._queue(app, chat_id, when)
            await self._save(chat_id, when)

    async def _send(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        job = context.job
        chat_id = job.chat_id
        if self._job is not job or chat_id != load_chat_id():
            return

        sent_at = None
        try:
            if is_waking_hours():
                topic = await self.conversation.generate_topic(chat_id)
                if self._job is not job or chat_id != load_chat_id():
                    return
                if is_waking_hours():
                    await context.bot.send_message(chat_id=chat_id, text=topic)
                    sent_at = datetime.now(timezone.utc)
                    self.conversation.remember_proactive_message(chat_id, topic, sent_at)
                    logger.info("Proactive message sent: %s", topic[:100])
        except Exception:
            logger.exception("Failed to send proactive message")

        await self.plan(context.application, chat_id, already_idle=sent_at is None, replacing=job)
        if sent_at and self.analytics:
            try:
                await self.analytics.record_proactive(chat_id, topic, now=sent_at)
            except Exception as exc:
                logger.warning("Failed to record proactive message: %s", exc)
