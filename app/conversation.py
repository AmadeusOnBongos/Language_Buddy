import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from time import perf_counter
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.config import settings
from app.db import AnalyticsStore
from app.llm_client import LLMClient, LLMResponse
from app.memory_store import MemoryStore
from app.prompts import (
    build_converser_prompt,
    build_reviewer_prompt,
    build_session_summary_prompt,
    build_topic_prompt,
)

logger = logging.getLogger(__name__)

SummaryItem = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]


class SessionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recap: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    topics: list[SummaryItem] = Field(max_length=5)
    open_follow_ups: list[SummaryItem] = Field(max_length=5)
    resolved_updates: list[SummaryItem] = Field(max_length=5)


def _llm_call(role: str, response: LLMResponse, latency_ms: int) -> dict:
    usage = response.usage
    return {
        "role": role,
        "model": response.model,
        "input_tokens": usage.input_tokens if usage else None,
        "output_tokens": usage.output_tokens if usage else None,
        "latency_ms": latency_ms,
    }


def _parse_json_object(text: str) -> dict | None:
    if not text or not text.strip():
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            parsed = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


def _build_proactive_sessions(
    exchanges: list[dict], zone: ZoneInfo, *, text_budget: int = 6000
) -> list[dict]:
    # Rows arrive newest first. Spend the text budget on the newest turns,
    # then put the retained turns back in reading order within each session.
    remaining = text_budget
    sessions = {}
    turn_counts = {}
    for exchange in exchanges:
        if remaining <= 0:
            break
        group_id = exchange["group_id"]
        session = sessions.setdefault(
            group_id, {"truncated": exchange["has_older_turns"], "exchanges": []}
        )
        turn_counts[group_id] = exchange["turn_count"]
        user_text = exchange["user_message"]
        bot_text = exchange["bot_reply"]
        if len(user_text) + len(bot_text) > remaining:
            # Keep some of both messages if possible, with spare room going to
            # whichever message is longer.
            user_limit = max((remaining + 1) // 2, remaining - len(bot_text))
            user_text = user_text[:user_limit]
            bot_text = bot_text[: remaining - len(user_text)]
            session["truncated"] = True
        remaining -= len(user_text) + len(bot_text)
        session["exchanges"].append(
            {
                "timestamp": exchange["created_at"].astimezone(zone).isoformat(),
                "user_message": user_text,
                "bot_response": bot_text,
            }
        )

    for group_id, session in sessions.items():
        turns = session["exchanges"]
        if len(turns) < turn_counts[group_id]:
            session["truncated"] = True
        turns.reverse()
    return list(sessions.values())


class ConversationManager:
    def __init__(
        self,
        llm: LLMClient,
        memory: MemoryStore,
        analytics: AnalyticsStore | None = None,
    ):
        self.llm = llm
        self.memory = memory
        self.analytics = analytics
        self._histories: dict[int, list[dict]] = {}
        self._latest_reviews: dict[int, dict] = {}
        self._proactive_questions: dict[int, list[tuple[datetime, str]]] = {}
        self._last_user_message: dict[int, datetime] = {}

    async def process_message(self, chat_id: int, user_message: str) -> str:
        self._last_user_message[chat_id] = datetime.now(timezone.utc)
        if chat_id not in self._histories:
            self._histories[chat_id] = []

        started = perf_counter()
        session_id = None
        if self.analytics:
            try:
                session_id = await self.analytics.start_or_touch_session(chat_id)
            except Exception as e:
                logger.warning(f"Analytics session capture failed: {e}")

        similar = self.memory.search_similar(user_message)
        logger.info(
            "RAG retrieved %d exchanges (id, cosine distance): %s",
            len(similar),
            [(s["id"], round(s["distance"], 4)) for s in similar],
        )
        context_docs = [s["document"] for s in similar]

        reviewer_msgs = build_reviewer_prompt(
            user_message=user_message,
            conversation_history=self._histories[chat_id],
        )
        logger.info("Calling reviewer...")
        reviewer_started = perf_counter()
        review_response = await self.llm.async_chat(
            reviewer_msgs,
            temperature=settings.reviewer_temperature,
            model=settings.reviewer_model or settings.llm_model,
        )
        reviewer_latency_ms = int((perf_counter() - reviewer_started) * 1000)
        review_result = review_response.content
        logger.info(f"Review result: {review_result[:300]}")

        topic = None
        has_errors = False
        errors: list[dict] = []
        review_json = _parse_json_object(review_result)
        if review_json is None:
            logger.warning(
                "Reviewer output was empty or unparseable (len=%d): %r",
                len(review_result),
                review_result[:200],
            )

        if isinstance(review_json, dict):
            topic = review_json.get("topic")
            has_errors = bool(review_json.get("has_errors", False))
            raw_errors = review_json.get("errors") or []
            if isinstance(raw_errors, list):
                for error in raw_errors:
                    if not isinstance(error, dict) or not error.get("original"):
                        continue
                    errors.append(
                        {
                            "category": error.get("category") or "other",
                            "severity": error.get("type")
                            or error.get("severity")
                            or "unknown",
                            "original": error["original"],
                            "corrected": error.get("corrected"),
                            "german_explanation": error.get("german_explanation"),
                            "english_explanation": error.get("english_explanation"),
                        }
                    )
        if errors:
            has_errors = True

        recent_from_store = []
        if not self._histories[chat_id]:
            recent_from_store = [
                r["document"]
                for r in self.memory.get_recent_exchanges(limit=3)
            ]

        all_context = context_docs + recent_from_store
        converser_msgs = build_converser_prompt(
            user_message=user_message,
            review_result=(
                json.dumps({**review_json, "has_errors": True}, ensure_ascii=False)
                if has_errors
                else None
            ),
            conversation_history=self._histories[chat_id],
            retrieved_context=all_context,
            previous_review=(
                json.dumps(self._latest_reviews[chat_id], ensure_ascii=False)
                if not has_errors and chat_id in self._latest_reviews
                else None
            ),
        )

        logger.info("Calling converser...")
        converser_started = perf_counter()
        converser_response = await self.llm.async_chat(
            converser_msgs,
            temperature=settings.converser_temperature,
        )
        converser_latency_ms = int((perf_counter() - converser_started) * 1000)
        bot_reply = converser_response.content
        logger.info(f"Bot reply: {bot_reply[:300]}")

        self.memory.add_exchange(user_message, bot_reply, topic=topic)

        if self.analytics:
            try:
                exchange_id = await self.analytics.record_exchange(
                    chat_id=chat_id,
                    session_id=session_id,
                    user_message=user_message,
                    bot_reply=bot_reply,
                    topic=topic,
                    has_errors=has_errors,
                    latency_ms=int((perf_counter() - started) * 1000),
                    errors=errors,
                    llm_calls=[
                        _llm_call("reviewer", review_response, reviewer_latency_ms),
                        _llm_call("converser", converser_response, converser_latency_ms),
                    ],
                )
                await self.analytics.mark_proactive_replied(chat_id, exchange_id)
            except Exception as e:
                logger.warning(f"Analytics exchange capture failed: {e}")

        self._histories[chat_id].append({"role": "user", "content": user_message})
        self._histories[chat_id].append({"role": "assistant", "content": bot_reply})
        self._histories[chat_id] = self._histories[chat_id][-20:]
        if errors:
            self._latest_reviews[chat_id] = {
                "user_message": user_message,
                "errors": errors,
            }

        return bot_reply

    async def _prepare_session_summary(
        self,
        analytics: AnalyticsStore,
        chat_id: int,
        cutoff: datetime,
        now: datetime,
        zone: ZoneInfo,
    ) -> dict | None:
        exchanges = await analytics.latest_closed_session_for_summary(chat_id, cutoff, now)
        if not exchanges:
            return None

        transcript = _build_proactive_sessions(exchanges, zone, text_budget=12000)[0]
        newest = exchanges[0]
        oldest = exchanges[len(transcript["exchanges"]) - 1]
        source = json.dumps([oldest["id"], newest["id"], transcript], sort_keys=True)
        fingerprint = hashlib.sha256(source.encode()).hexdigest()

        if newest["source_fingerprint"] == fingerprint:
            summary = SessionSummary.model_validate(newest["summary"]).model_dump()
        else:
            started = perf_counter()
            response = await self.llm.async_chat(
                build_session_summary_prompt(transcript), temperature=0.2
            )
            latency = int((perf_counter() - started) * 1000)
            # Use the same tolerant object parsing as reviewer output, then validate fields.
            parsed = _parse_json_object(response.content)
            summary = SessionSummary.model_validate(parsed).model_dump()
            await analytics.save_session_summary(
                summary, fingerprint, newest, oldest, transcript["truncated"]
            )
            try:
                await analytics.record_llm_call(**_llm_call("session_summary", response, latency))
            except Exception:
                logger.warning("Session summary LLM usage capture failed")

        return {
            "source_from": oldest["created_at"].astimezone(zone).isoformat(),
            "source_to": newest["created_at"].astimezone(zone).isoformat(),
            "truncated": transcript["truncated"],
            **summary,
        }

    async def generate_topic(self, chat_id: int) -> str:
        zone = ZoneInfo(settings.timezone)
        utc_now = datetime.now(timezone.utc)
        now = utc_now.astimezone(zone)
        cutoff = utc_now - timedelta(hours=48)
        recent_sessions = []
        recent_topics = []
        session_summary = None
        questions = {
            sent_at: (text, False)
            for sent_at, text in self._proactive_questions.get(chat_id, [])
        }
        if self.analytics:
            try:
                exchanges, recent_topics = await self.analytics.recent_proactive_context(
                    chat_id, cutoff, utc_now
                )
                recent_sessions = _build_proactive_sessions(exchanges, zone)
            except Exception as exc:
                logger.warning("Could not load proactive conversation context: %s", exc)

            if recent_sessions:
                try:
                    session_summary = await asyncio.wait_for(
                        self._prepare_session_summary(
                            self.analytics, chat_id, cutoff, utc_now, zone
                        ),
                        timeout=12,
                    )
                except asyncio.TimeoutError:
                    logger.warning("Session summary preparation timed out; using recent exchanges")
                except Exception as exc:
                    logger.warning(
                        "Could not prepare session summary (%s); using recent exchanges",
                        type(exc).__name__,
                    )

            try:
                stored_questions = await self.analytics.recent_proactive_questions(
                    chat_id, cutoff, utc_now
                )
                for sent_at, text, answered in stored_questions:
                    questions[sent_at] = (text, answered)
            except Exception as exc:
                logger.warning("Could not load proactive reply history: %s", exc)

        last_user_message = self._last_user_message.get(chat_id)
        recent_questions = []
        for sent_at in sorted(t for t in questions if cutoff <= t <= utc_now)[-5:]:
            text, answered = questions[sent_at]
            recent_questions.append(
                {
                    "timestamp": sent_at.astimezone(now.tzinfo).isoformat(),
                    "text": text,
                    "user_message_followed": answered or (
                        last_user_message is not None and last_user_message >= sent_at
                    ),
                }
            )
        logger.info(
            "Proactive context: %d sessions (%d exchanges) and %d sent questions within 48h",
            len(recent_sessions),
            sum(len(session["exchanges"]) for session in recent_sessions),
            len(recent_questions),
        )
        topic_prompt = build_topic_prompt(
            recent_topics,
            recent_sessions=recent_sessions,
            recent_questions=recent_questions,
            current_time=now.isoformat(),
            session_summary=session_summary,
        )
        started = perf_counter()
        response = await self.llm.async_chat(
            [{"role": "user", "content": topic_prompt}],
            temperature=0.8,
        )
        if self.analytics:
            try:
                await self.analytics.record_llm_call(
                    **_llm_call(
                        "topic",
                        response,
                        int((perf_counter() - started) * 1000),
                    )
                )
            except Exception as e:
                logger.warning(f"Analytics topic capture failed: {e}")
        return response.content

    def remember_proactive_message(self, chat_id: int, message: str, sent_at: datetime) -> None:
        history = self._histories.setdefault(chat_id, [])
        history.append({"role": "assistant", "content": message})
        self._histories[chat_id] = history[-20:]
        questions = self._proactive_questions.setdefault(chat_id, [])
        questions.append((sent_at, message))
        self._proactive_questions[chat_id] = questions[-5:]

    def clear_history(self, chat_id: int) -> None:
        self._histories.pop(chat_id, None)
        self._latest_reviews.pop(chat_id, None)
        self._proactive_questions.pop(chat_id, None)
        self._last_user_message.pop(chat_id, None)
