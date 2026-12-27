CREATE TABLE IF NOT EXISTS sessions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chat_id BIGINT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    last_activity_at TIMESTAMPTZ NOT NULL
);

ALTER TABLE sessions ADD COLUMN IF NOT EXISTS ended_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_sessions_chat_last_activity
    ON sessions (chat_id, last_activity_at DESC);

CREATE TABLE IF NOT EXISTS exchanges (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chat_id BIGINT NOT NULL,
    session_id BIGINT REFERENCES sessions (id) ON DELETE SET NULL,
    user_message TEXT NOT NULL,
    bot_reply TEXT NOT NULL,
    topic TEXT,
    has_errors BOOLEAN NOT NULL DEFAULT FALSE,
    latency_ms INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_exchanges_chat_created
    ON exchanges (chat_id, created_at DESC);

CREATE TABLE IF NOT EXISTS session_summaries (
    session_id BIGINT PRIMARY KEY REFERENCES sessions (id) ON DELETE CASCADE,
    summary JSONB NOT NULL,
    source_fingerprint TEXT NOT NULL,
    source_first_exchange_id BIGINT NOT NULL,
    source_last_exchange_id BIGINT NOT NULL,
    source_started_at TIMESTAMPTZ NOT NULL,
    source_ended_at TIMESTAMPTZ NOT NULL,
    source_truncated BOOLEAN NOT NULL,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS errors (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    exchange_id BIGINT NOT NULL REFERENCES exchanges (id) ON DELETE CASCADE,
    category TEXT NOT NULL DEFAULT 'other',
    severity TEXT NOT NULL DEFAULT 'unknown',
    original TEXT NOT NULL,
    corrected TEXT,
    german_explanation TEXT,
    english_explanation TEXT
);

CREATE INDEX IF NOT EXISTS idx_errors_exchange ON errors (exchange_id);
CREATE INDEX IF NOT EXISTS idx_errors_category ON errors (category);

CREATE TABLE IF NOT EXISTS llm_calls (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    exchange_id BIGINT REFERENCES exchanges (id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    model TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    latency_ms INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_llm_calls_exchange ON llm_calls (exchange_id);
CREATE INDEX IF NOT EXISTS idx_llm_calls_role_created
    ON llm_calls (role, created_at DESC);

CREATE TABLE IF NOT EXISTS proactive_messages (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chat_id BIGINT NOT NULL,
    topic_text TEXT NOT NULL,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    replied_at TIMESTAMPTZ,
    reply_exchange_id BIGINT REFERENCES exchanges (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_proactive_chat_sent
    ON proactive_messages (chat_id, sent_at DESC);

CREATE INDEX IF NOT EXISTS idx_proactive_unreplied
    ON proactive_messages (chat_id) WHERE replied_at IS NULL;

CREATE TABLE IF NOT EXISTS proactive_schedule (
    chat_id BIGINT PRIMARY KEY,
    next_run_at TIMESTAMPTZ NOT NULL
);
