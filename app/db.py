import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AnalyticsStore:
    def __init__(self, database_url: str, session_gap_minutes: int = 30):
        self._session_gap = timedelta(minutes=session_gap_minutes)
        self._pool = ConnectionPool(
            conninfo=database_url,
            min_size=1,
            max_size=4,
            timeout=10.0,
            open=True,
        )
        try:
            self._init_schema()
        except Exception:
            self._pool.close()
            raise

    def _init_schema(self) -> None:
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        with self._pool.connection(timeout=5.0) as conn:
            with conn.cursor() as cur:
                cur.execute(schema)
        logger.info("Analytics schema ready")

    async def start_or_touch_session(
        self, chat_id: int, now: Optional[datetime] = None
    ) -> int:
        return await asyncio.to_thread(
            self._start_or_touch_session, chat_id, now or _utcnow()
        )

    def _start_or_touch_session(self, chat_id: int, now: datetime) -> int:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, last_activity_at, ended_at
                    FROM sessions
                    WHERE chat_id = %s
                    ORDER BY last_activity_at DESC
                    LIMIT 1
                    """,
                    (chat_id,),
                )
                row = cur.fetchone()
                if row and row[2] is None and now - row[1] >= self._session_gap:
                    cur.execute(
                        "UPDATE sessions SET ended_at = %s WHERE id = %s",
                        (row[1] + self._session_gap, row[0]),
                    )
                    row = None
                if row is None or row[2] is not None:
                    cur.execute(
                        """
                        INSERT INTO sessions (chat_id, started_at, last_activity_at)
                        VALUES (%s, %s, %s)
                        RETURNING id
                        """,
                        (chat_id, now, now),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE sessions
                        SET last_activity_at = %s
                        WHERE id = %s
                        RETURNING id
                        """,
                        (now, row[0]),
                    )
                return cur.fetchone()[0]

    async def end_session(self, chat_id: int) -> None:
        await asyncio.to_thread(self._end_session, chat_id, _utcnow())

    def _end_session(self, chat_id: int, now: datetime) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET ended_at = LEAST(%s, last_activity_at + %s)
                WHERE ended_at IS NULL AND id = (
                    SELECT id FROM sessions WHERE chat_id = %s
                    ORDER BY last_activity_at DESC LIMIT 1
                )
                """,
                (now, self._session_gap, chat_id),
            )

    async def get_next_proactive(self, chat_id: int) -> datetime | None:
        return await asyncio.to_thread(self._get_next_proactive, chat_id)

    def _get_next_proactive(self, chat_id: int) -> datetime | None:
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT next_run_at FROM proactive_schedule WHERE chat_id = %s",
                (chat_id,),
            ).fetchone()
            return row[0] if row else None

    async def set_next_proactive(self, chat_id: int, when: datetime | None) -> None:
        await asyncio.to_thread(self._set_next_proactive, chat_id, when)

    def _set_next_proactive(self, chat_id: int, when: datetime | None) -> None:
        with self._pool.connection() as conn:
            if when is None:
                conn.execute("DELETE FROM proactive_schedule WHERE chat_id = %s", (chat_id,))
                return
            conn.execute(
                """
                INSERT INTO proactive_schedule (chat_id, next_run_at) VALUES (%s, %s)
                ON CONFLICT (chat_id) DO UPDATE SET next_run_at = EXCLUDED.next_run_at
                """,
                (chat_id, when),
            )

    async def recent_proactive_context(
        self, chat_id: int, since: datetime, until: datetime
    ) -> tuple[list[dict], list[str]]:
        return await asyncio.to_thread(self._recent_proactive_context, chat_id, since, until)

    def _recent_proactive_context(
        self, chat_id: int, since: datetime, until: datetime
    ) -> tuple[list[dict], list[str]]:
        with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                WITH eligible AS (
                    SELECT id, session_id, created_at,
                        first_value(id) OVER newest_turn AS group_id,
                        first_value(created_at) OVER newest_turn AS group_time,
                        count(*) OVER session_turns AS turn_count
                    FROM exchanges
                    WHERE chat_id = %s AND created_at BETWEEN %s AND %s
                    WINDOW
                        session_turns AS (PARTITION BY session_id,
                            CASE WHEN session_id IS NULL THEN id END),
                        newest_turn AS (session_turns ORDER BY created_at DESC, id DESC)
                ), ranked AS (
                    SELECT *, dense_rank() OVER (ORDER BY group_time DESC, group_id DESC)
                        AS group_rank
                    FROM eligible
                ), selected AS (
                    SELECT * FROM ranked
                    WHERE group_rank <= 3
                    ORDER BY created_at DESC, id DESC LIMIT 24
                )
                SELECT s.group_id, s.turn_count, s.created_at, e.user_message, e.bot_reply,
                    EXISTS (
                        SELECT 1 FROM exchanges AS older
                        WHERE older.chat_id = e.chat_id AND older.session_id = s.session_id
                            AND older.created_at < %s
                    ) AS has_older_turns
                FROM selected AS s
                JOIN exchanges AS e ON e.id = s.id
                ORDER BY s.created_at DESC, s.id DESC
                """,
                (chat_id, since, until, since),
            )
            exchanges = cur.fetchall()
            cur.execute(
                """
                SELECT topic FROM (
                    SELECT DISTINCT ON (lower(btrim(topic))) btrim(topic) AS topic,
                        created_at, id
                    FROM exchanges
                    WHERE chat_id = %s AND created_at BETWEEN %s AND %s
                        AND lower(btrim(topic)) NOT IN ('', 'general', 'allgemein')
                    ORDER BY lower(btrim(topic)), created_at DESC, id DESC
                ) AS latest_topics
                ORDER BY created_at DESC, id DESC LIMIT 5
                """,
                (chat_id, since, until),
            )
            return exchanges, [row["topic"] for row in cur.fetchall()]

    async def latest_closed_session_for_summary(
        self, chat_id: int, since: datetime, until: datetime
    ) -> list[dict]:
        return await asyncio.to_thread(self._latest_closed_session_for_summary, chat_id, since, until)

    def _latest_closed_session_for_summary(
        self, chat_id: int, since: datetime, until: datetime
    ) -> list[dict]:
        with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                WITH candidate AS (
                    SELECT s.id, count(*) AS turn_count
                    FROM sessions AS s
                    JOIN exchanges AS e ON e.session_id = s.id AND e.chat_id = s.chat_id
                    WHERE s.chat_id = %s AND s.last_activity_at >= %s
                        AND COALESCE(s.ended_at, s.last_activity_at + %s) <= %s
                    GROUP BY s.id
                    HAVING min(e.created_at) >= %s AND max(e.created_at) <= %s
                    ORDER BY max(e.created_at) DESC, max(e.id) DESC
                    LIMIT 1
                )
                SELECT c.id AS group_id, c.turn_count, false AS has_older_turns,
                    e.id, e.created_at, e.user_message, e.bot_reply,
                    saved.summary, saved.source_fingerprint
                FROM candidate AS c
                JOIN exchanges AS e ON e.session_id = c.id AND e.chat_id = %s
                LEFT JOIN session_summaries AS saved ON saved.session_id = c.id
                ORDER BY e.created_at DESC, e.id DESC LIMIT 40
                """,
                (chat_id, since, self._session_gap, until, since, until, chat_id),
            )
            return cur.fetchall()

    async def save_session_summary(
        self, summary: dict, fingerprint: str, newest: dict, oldest: dict, truncated: bool
    ) -> None:
        await asyncio.to_thread(
            self._save_session_summary, summary, fingerprint, newest, oldest, truncated
        )

    def _save_session_summary(
        self, summary: dict, fingerprint: str, newest: dict, oldest: dict, truncated: bool
    ) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO session_summaries (
                    session_id, summary, source_fingerprint, source_first_exchange_id,
                    source_last_exchange_id, source_started_at, source_ended_at, source_truncated
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (session_id) DO UPDATE SET
                    summary = EXCLUDED.summary,
                    source_fingerprint = EXCLUDED.source_fingerprint,
                    source_first_exchange_id = EXCLUDED.source_first_exchange_id,
                    source_last_exchange_id = EXCLUDED.source_last_exchange_id,
                    source_started_at = EXCLUDED.source_started_at,
                    source_ended_at = EXCLUDED.source_ended_at,
                    source_truncated = EXCLUDED.source_truncated,
                    generated_at = now()
                WHERE session_summaries.source_fingerprint <> EXCLUDED.source_fingerprint
                """,
                (
                    newest["group_id"], Jsonb(summary), fingerprint, oldest["id"], newest["id"],
                    oldest["created_at"], newest["created_at"], truncated,
                ),
            )

    async def recent_proactive_questions(
        self, chat_id: int, since: datetime, until: datetime
    ) -> list[tuple[datetime, str, bool]]:
        return await asyncio.to_thread(self._recent_proactive_questions, chat_id, since, until)

    def _recent_proactive_questions(
        self, chat_id: int, since: datetime, until: datetime
    ) -> list[tuple[datetime, str, bool]]:
        with self._pool.connection() as conn:
            return conn.execute(
                """
                SELECT p.sent_at, p.topic_text, COALESCE(p.replied_at <= %s, false) OR EXISTS (
                    SELECT 1 FROM exchanges AS e
                    WHERE e.chat_id = p.chat_id AND e.created_at > p.sent_at
                        AND e.created_at <= %s
                )
                FROM proactive_messages AS p
                WHERE p.chat_id = %s AND p.sent_at BETWEEN %s AND %s
                ORDER BY p.sent_at DESC, p.id DESC LIMIT 5
                """,
                (until, until, chat_id, since, until),
            ).fetchall()

    async def record_exchange(
        self,
        chat_id: int,
        session_id: Optional[int],
        user_message: str,
        bot_reply: str,
        topic: Optional[str],
        has_errors: bool,
        latency_ms: int,
        errors: list[dict],
        llm_calls: list[dict],
        now: Optional[datetime] = None,
    ) -> int:
        return await asyncio.to_thread(
            self._record_exchange,
            chat_id,
            session_id,
            user_message,
            bot_reply,
            topic,
            has_errors,
            latency_ms,
            errors,
            llm_calls,
            now or _utcnow(),
        )

    def _record_exchange(
        self,
        chat_id: int,
        session_id: Optional[int],
        user_message: str,
        bot_reply: str,
        topic: Optional[str],
        has_errors: bool,
        latency_ms: int,
        errors: list[dict],
        llm_calls: list[dict],
        now: datetime,
    ) -> int:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO exchanges (
                        chat_id, session_id, user_message, bot_reply,
                        topic, has_errors, latency_ms, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        chat_id,
                        session_id,
                        user_message,
                        bot_reply,
                        topic,
                        has_errors,
                        latency_ms,
                        now,
                    ),
                )
                exchange_id = cur.fetchone()[0]

                if session_id is not None:
                    cur.execute(
                        """
                        UPDATE sessions SET last_activity_at = GREATEST(last_activity_at, %s)
                        WHERE id = %s AND ended_at IS NULL
                        """,
                        (now, session_id),
                    )

                if errors:
                    cur.executemany(
                        """
                        INSERT INTO errors (
                            exchange_id, category, severity, original,
                            corrected, german_explanation, english_explanation
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        [
                            (
                                exchange_id,
                                error.get("category") or "other",
                                error.get("severity") or "unknown",
                                error["original"],
                                error.get("corrected"),
                                error.get("german_explanation"),
                                error.get("english_explanation"),
                            )
                            for error in errors
                        ],
                    )

                for call in llm_calls:
                    cur.execute(
                        """
                        INSERT INTO llm_calls (
                            exchange_id, role, model, input_tokens,
                            output_tokens, latency_ms, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            exchange_id,
                            call["role"],
                            call.get("model"),
                            call.get("input_tokens"),
                            call.get("output_tokens"),
                            call.get("latency_ms"),
                            now,
                        ),
                    )
                return exchange_id

    async def record_llm_call(
        self,
        role: str,
        model: Optional[str] = None,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        latency_ms: Optional[int] = None,
        now: Optional[datetime] = None,
    ) -> None:
        await asyncio.to_thread(
            self._record_llm_call,
            role,
            model,
            input_tokens,
            output_tokens,
            latency_ms,
            now or _utcnow(),
        )

    def _record_llm_call(
        self,
        role: str,
        model: Optional[str],
        input_tokens: Optional[int],
        output_tokens: Optional[int],
        latency_ms: Optional[int],
        now: datetime,
    ) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO llm_calls (
                    role, model, input_tokens, output_tokens, latency_ms, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (role, model, input_tokens, output_tokens, latency_ms, now),
            )

    async def record_proactive(
        self, chat_id: int, topic_text: str, now: Optional[datetime] = None
    ) -> int:
        return await asyncio.to_thread(
            self._record_proactive, chat_id, topic_text, now or _utcnow()
        )

    def _record_proactive(self, chat_id: int, topic_text: str, now: datetime) -> int:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO proactive_messages (chat_id, topic_text, sent_at)
                    VALUES (%s, %s, %s)
                    RETURNING id
                    """,
                    (chat_id, topic_text, now),
                )
                return cur.fetchone()[0]

    async def mark_proactive_replied(
        self,
        chat_id: int,
        exchange_id: int,
        now: Optional[datetime] = None,
    ) -> None:
        await asyncio.to_thread(
            self._mark_proactive_replied, chat_id, exchange_id, now or _utcnow()
        )

    def _mark_proactive_replied(
        self, chat_id: int, exchange_id: int, now: datetime
    ) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                UPDATE proactive_messages AS p
                SET replied_at = %s, reply_exchange_id = %s
                WHERE p.id = (
                    SELECT p2.id
                    FROM proactive_messages AS p2
                    WHERE p2.chat_id = %s
                      AND p2.replied_at IS NULL
                      AND p2.sent_at <= %s
                      AND NOT EXISTS (
                          SELECT 1
                          FROM exchanges AS e
                          WHERE e.chat_id = p2.chat_id
                            AND e.created_at > p2.sent_at
                            AND e.id <> %s
                      )
                    ORDER BY p2.sent_at DESC
                    LIMIT 1
                )
                """,
                (now, exchange_id, chat_id, now, exchange_id),
            )

    def close(self) -> None:
        self._pool.close()
