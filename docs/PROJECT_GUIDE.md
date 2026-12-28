# Language_Buddy — Project Guide & Wiki

This is the **plain-language explainer** for the project: how every piece works,
how the parts fit together, and the concepts behind them (Docker, Postgres, RAG,
vector databases, LLMs, async, and so on). It is written to be re-read whenever
something feels confusing.

> **Intended reader:** the project owner (and future you). No prior Docker or
> database knowledge is assumed. Where a term is jargon, it is explained the
> first time it appears and again in the [Glossary](#12-glossary).

**Related docs**
- [`AGENTS.md`](../AGENTS.md) — fast architecture reference + conventions for agents.
- [`docs/TIMELINE.md`](TIMELINE.md) — project history, decisions, roadmap, gotchas.
- [`README.md`](../README.md) — short user-facing story.

**Maintenance (see `AGENTS.md`)**: whenever a new concept/feature/tool enters the
project, add an explanation here (what it is, what tools it uses, how it works).
Whenever the owner asks a conceptual question, record it in the
[Questions & Answers log](#13-questions--answers-log) and make sure its answer is
somewhere in this doc.

---

## Table of contents

1. [What the project is](#1-what-the-project-is)
2. [The 30-second mental model](#2-the-30-second-mental-model)
3. [Repository layout & file reference](#3-repository-layout--file-reference)
4. [How the parts work together](#4-how-the-parts-work-together)
5. [Concepts explained](#5-concepts-explained)
6. [The database (tables & data model)](#6-the-database-tables--data-model)
7. [Configuration reference](#7-configuration-reference)
8. [Running it locally](#8-running-it-locally)
9. [How Docker is used to deploy](#9-how-docker-is-used-to-deploy)
10. [Design decisions & why](#10-design-decisions--why)
11. [Known limitations & gotchas](#11-known-limitations--gotchas)
12. [Glossary](#12-glossary)
13. [Questions & Answers log](#13-questions--answers-log)
14. [What's not covered yet (deferred topics)](#14-whats-not-covered-yet-deferred-topics)

---

## 1. What the project is

A **Telegram bot that helps one person practice German (A1–A2)**. It does three
things:

1. **Converses** — you write German; the bot replies like a friendly language
   partner. A separate "reviewer" step checks your message for mistakes and the
   "converser" folds corrections into the reply.
2. **Proactively messages** — on a random schedule during waking hours
   (default 9:00–22:00 Europe/Berlin) it sends a German topic to keep practice
   habitual.
3. **Remembers & measures** — past exchanges are embedded for semantic recall
   (RAG), and every exchange/mistake/LLM call is logged to Postgres for future
   analytics.

It was built for the Gemma4 hackathon and doubles as a learning vehicle for
LLMs, RAG, and backend deployment. It is built **incrementally** on purpose.

---

## 2. The 30-second mental model

- `app/bot.py` is the **front door** (Telegram entrypoint and wiring).
- `app/conversation.py` is the **conductor** (runs the two-LLM pipeline).
- `app/llm_client.py` talks to the **LLM provider** (Groq/OpenAI).
- `app/prompts.py` holds the **text prompts** ("personality"/instructions).
- `app/memory_store.py` is the **long-term memory** (RAG via ChromaDB).
- `app/db.py` + `app/schema.sql` are the **analytics recorder** (Postgres).
- `app/scheduler.py` is the **proactive alarm clock**.
- `app/config.py` reads **`.env`** into typed settings; `app/paths.py` turns
  `DATA_DIR` into real file paths.
- `docker-compose.yml` currently runs the **Postgres database**; later it will
  also run the bot container itself.

One message flows: **Telegram → bot → conversation → memory(search) →
LLM(reviewer) → LLM(converser) → memory(store) → Postgres(log) → Telegram reply.**

---

## 3. Repository layout & file reference

```
Language_Buddy/
├── app/                     # application package (run with `python -m app.bot`)
│   ├── __init__.py          # makes `app` an importable package (empty on purpose)
│   ├── bot.py               # entrypoint: handlers, wiring, polling/webhook
│   ├── config.py            # typed settings loaded from .env (pydantic-settings)
│   ├── paths.py             # DATA_DIR + data_path() helper, creates the dir
│   ├── conversation.py      # ConversationManager: the reviewer→converser pipeline
│   ├── prompts.py           # system prompts + prompt builders
│   ├── llm_client.py        # LLMClient interface + Groq/OpenAI implementations
│   ├── memory_store.py      # ChromaDB vector memory (RAG)
│   ├── db.py                # AnalyticsStore: Postgres writes (sessions/exchanges…)
│   ├── schema.sql           # idempotent table/index definitions
│   └── scheduler.py         # proactive-message job loop
├── docs/
│   ├── TIMELINE.md          # durable project memory (history/roadmap/decisions)
│   └── PROJECT_GUIDE.md     # this file
├── run_bot.sh               # Linux launcher (python -m app.bot)
├── run_bot.ps1              # Windows PowerShell launcher
├── run_bot.cmd              # Windows double-click trampoline
├── docker-compose.yml       # currently the `db` (Postgres) service
├── requirements.txt         # pinned Python dependencies
├── .env.example             # template for local config (copy to .env)
├── .gitignore               # keeps secrets/data out of git
├── opencode.json            # opencode permissions (denies reading/writing .env)
├── README.md                # short user-facing overview
└── AGENTS.md                # agent/human architecture reference + rules
```

### File-by-file

| File | What it does |
| --- | --- |
| `app/bot.py` | Builds the LLM client and stores, registers `/start`, `/bye`, `/end`, `/next`, and text handlers, and runs polling or webhooks. |
| `app/config.py` | Defines `Settings` (pydantic-settings) with types/defaults and reads `.env`. Exposes a single `settings` object used across the app. |
| `app/paths.py` | Turns `settings.data_dir` into a `Path`, creates it if missing, and returns file locations via `data_path(name)`. |
| `app/conversation.py` | `ConversationManager.process_message()` orchestrates one exchange; `generate_topic(chat_id)` makes contextual proactive messages; `remember_proactive_message()` retains sent questions; `clear_history()` resets a chat's in-memory state. |
| `app/prompts.py` | Holds `REVIEWER_SYSTEM`, `CONVERSER_SYSTEM`, `TOPIC_GENERATOR` and the builder functions that assemble message lists. |
| `app/llm_client.py` | `LLMClient` abstract base; `GroqClient` (uses the OpenAI `responses` API) and `OpenAIClient` (uses `chat.completions`); `get_llm_client()` factory. Normalizes token usage into `LLMUsage`. |
| `app/memory_store.py` | `MemoryStore`: FastEmbed embeddings + persistent ChromaDB collection. `add_exchange`, `search_similar`, `get_recent_exchanges`, `count`. |
| `app/db.py` | `AnalyticsStore`: psycopg v3 + `ConnectionPool`. Manages sessions (gap heuristic), exchanges + errors + LLM calls in one transaction, proactive rows, and nudge→reply linking. |
| `app/schema.sql` | Idempotent setup for exchanges, sessions, error/LLM analytics, sent check-ins, and the pending schedule. |
| `app/scheduler.py` | `ProactiveScheduler` replaces, persists, and runs one pending job for the registered chat. |
| `docker-compose.yml` | Defines `db` (Postgres 16) and `bot` (built from `Dockerfile`); see §5.4 and §9. |
| `Dockerfile` | Recipe for the bot image (base image, deps, entrypoint); see §9. |
| `.dockerignore` | Files excluded from the image build context (secrets, `.venv`, docs, data). |
| `run_bot.*` | Convenience launchers that use `.venv` and run `python -m app.bot`. |
| `.env.example` | Documents every config key; copy to `.env` and fill secrets. |

---

## 4. How the parts work together

### 4.1 Diagram

```
                         ┌─────────────────────────┐
   Telegram servers ◄───►│  app/bot.py             │  (polling: bot asks for
   (user's phone)        │  handlers + wiring       │   updates; webhook: Telegram
                         └───────────┬─────────────┘   posts to us)
                                     │ process_message()
                         ┌───────────▼─────────────┐
                         │ app/conversation.py     │  the conductor
                         └──┬───────┬───────┬──────┘
                            │       │       │
             ┌──────────────▼─┐ ┌───▼────┐ ┌▼───────────────┐
             │ app/prompts.py │ │ app/   │ │ app/db.py      │
             │ (text)         │ │ llm_   │ │ (Postgres)     │
             └────────────────┘ │ client │ └──────┬─────────┘
                                └───┬────┘        │
                ┌───────────────────┘             │
                ▼                                 ▼
        Groq / OpenAI API                Postgres container "db"
        (the actual LLM)                 (docker-compose, volume)

             app/memory_store.py ──► ChromaDB (DATA_DIR/chroma_data) + FastEmbed

   app/config.py (reads .env) ──► `settings` ──► used by nearly every module
   app/paths.py ──► DATA_DIR-relative paths (chroma_data/, chat_id.txt)
   app/scheduler.py ──► job queue → generate_topic(chat_id) → Telegram + chat history + proactive_messages
```

### 4.2 Startup sequence (`app/bot.py:main`)

1. Load `settings` (already imported; reads `.env` when `app.config` is imported).
2. Build the LLM client via `get_llm_client()` (Groq or OpenAI).
3. If `DATABASE_URL` is set, construct `AnalyticsStore` (opens a connection pool,
   applies `schema.sql`). If unset, analytics is skipped. If set but Postgres is
   unreachable **at startup**, this fails fast.
4. Construct `MemoryStore` (loads the embedding model, opens Chroma).
5. Construct `ConversationManager(llm, memory, analytics)`.
6. Build the Telegram `Application` and register command and text handlers.
7. The application's `post_init` hook restores or creates the pending check-in.
8. Run polling (default) or webhook.

### 4.3 One exchange, step by step (`app/conversation.py:process_message`)

When you send a German message:

1. **bot.py `handle_message`** receives the update, extracts `chat_id` + text and
   calls `process_message`.
2. Ensure an **in-memory history** list exists for this chat.
3. **Session tracking** (if analytics on): `start_or_touch_session` inserts a new
   `sessions` row or refreshes `last_activity_at` (gap heuristic — see §5.15).
4. **RAG retrieval**: `memory.search_similar(user_message)` embeds your message
   and asks Chroma for the top-k most similar past exchanges (default 5).
5. **Reviewer prompt**: `build_reviewer_prompt(...)` = reviewer system prompt +
   last 6 history messages + your new message.
6. **Reviewer LLM call**: `llm.async_chat(...)` with `reviewer_temperature`
   (default 0.3). Returns JSON: `topic`, `has_errors`, `errors[]`.
7. **Parse & normalize** the JSON. Each error gets `category`, `severity`
   (from `type`/`severity`), `original`, `corrected`, German + English
   explanations. Malformed entries are skipped; a missing category becomes
   `other`. Any parsed error forces `has_errors = true`.
8. **Cold-start context**: if the in-memory history is empty (e.g. after a
   restart), fetch the 3 most recent exchanges from Chroma so the bot isn't
   context-blind.
9. **Converser prompt**: `build_converser_prompt(...)` = converser system prompt +
   retrieved context + (only if errors) the reviewer analysis + full history +
   your message.
10. **Converser LLM call** with `converser_temperature` (default 0.7) → reply.
11. **Store in memory**: `memory.add_exchange(...)` embeds and writes the pair to
    Chroma.
12. **Analytics write**: `record_exchange(...)` does one transaction — the
    `exchanges` row, its `errors`, and its `llm_calls` (reviewer + converser).
    Then `mark_proactive_replied(...)` links a pending nudge if appropriate.
13. **Update in-memory history** (append user + assistant, trim to last 20).
14. Return the reply; `bot.py` sends it to Telegram.

If any step throws, `bot.py` logs it and sends a friendly apology — the user
never sees a stack trace.

### 4.4 Proactive message loop (`app/scheduler.py`)

1. `/start` registers one destination in `chat_id.txt`. Startup restores a
   future check-in for that chat from Postgres, or plans a fresh wait when no
   valid future time exists. Without a registered chat there is no job.
2. User text cancels the pending check-in before the reviewer runs. After the
   bot successfully replies, it plans the next one. `/end` closes the practice
   session immediately, preserves memory, and starts the random wait without
   the idle period. `/next` shows the time without moving it.
3. Before sending, the job checks waking hours and that it is still the active
   job, including after LLM generation. The topic generator uses recent Postgres
   sessions and up to five sent questions, with reply status when available.
4. A successful send enters the active history and `proactive_messages` but
   creates no standalone Chroma exchange or practice session. It starts another
   idle period, even if the user never answers. On send or generation failure,
   the bot logs the error and picks another normal random delay.

---

## 5. Concepts explained

### 5.1 Docker

**What it is:** a tool that packages an application **plus its entire runtime
environment** (Python version, system libraries, dependencies) into a single
portable **image**. Running that image produces a **container**.

**Why it exists:** to solve "it works on my machine." The same image behaves the
same on your Windows laptop, the Mint laptop, and a VPS. Without it, every
machine needs Python 3.10, `onnxruntime`'s system libs, matching package
versions, etc., installed by hand.

**Why this project uses it:** the deployment target is a home Ubuntu server. Docker gives
the server runs exactly what you tested locally, and `docker compose` runs the
bot **and** the database together with one command. It's also an explicit
learning goal of the project.

**Core vocabulary:**
- **Image** — a frozen, read-only snapshot built from a `Dockerfile` (a recipe).
- **Container** — a running instance of an image. Disposable; its internal
  filesystem resets when recreated.
- **Volume** — persistent storage that lives *outside* containers so data
  survives rebuilds. (Details in §5.3.)
- **Network** — a private virtual network; containers on it reach each other by
  service name (Docker provides DNS).
- **Registry** — where images are stored/shared (Docker Hub, GitHub Container
  Registry). `postgres:16-alpine` is pulled from a registry.

### 5.2 Images vs containers vs volumes

Think: **image = class**, **container = object**, **volume = a filing cabinet
that outlives the object**.

- Containers are meant to be replaced freely. If a container is deleted and
  recreated, anything written only inside it is lost.
- A **volume** is mounted at a path inside the container but stored on the host,
  so its contents persist across container recreation. This is why Postgres data
  (`/var/lib/postgresql/data`) and the embedding model cache get volumes.
- `docker compose down` stops/removes containers but **keeps** named volumes.
  `docker compose down -v` also deletes volumes (wipes data).

### 5.3 Dockerfile vs docker-compose (they are different things)

| | `Dockerfile` | `docker-compose.yml` |
| --- | --- | --- |
| Purpose | Build **one image** | Run a **multi-container stack** |
| Scope | One container | Many containers + network + volumes |
| Analogy | Recipe for one dish | The whole dinner menu/plan |
| Needed for the DB? | No — `postgres` has an official image | Yes, to run DB + bot together |

You need **both** eventually: a `Dockerfile` to package the bot (written in
Phase 2B), and `docker-compose.yml` to run `bot` + `db` together. These files
are **configuration**, not daily-edited code — they change only when you add a
dependency, add a service, or change runtime config. Changing Python code does
**not** require editing them; you rebuild instead.

### 5.4 `docker-compose.yml` field by field

Current file (`db` service):

- **`services:`** — the containers to run. Each key is one service.
- **`db:`** — the service name; also its hostname on the Docker network. Inside
  Compose, the bot reaches Postgres at host `db`, not `localhost`.
- **`image: postgres:16-alpine`** — use a prebuilt image (`postgres` repo, tag
  `16-alpine`). You don't write a Dockerfile for the DB.
- **`restart: unless-stopped`** — auto-restart on crash/reboot, unless you
  deliberately stop it.
- **`environment:`** — env vars inside the container.
  `${POSTGRES_USER:-language_buddy}` is **Compose substitution**: use
  `POSTGRES_USER` from the shell/`.env`, else fall back to the default after
  `:-`.
- **`ports: "127.0.0.1:5432:5432"`** — `HOST_IP:HOST_PORT:CONTAINER_PORT`. The
  `127.0.0.1` prefix exposes the DB **only to your machine**, not the LAN or
  internet. On a server you'd typically remove `ports` entirely so only other
  Compose services can reach Postgres.
- **`volumes: postgres_data:/var/lib/postgresql/data`** — a **named volume**
  mounted at Postgres's data directory, making data persistent.
- **`healthcheck:`** — runs `pg_isready` to decide if Postgres is truly ready,
  not just started. Fields: `test` (command), `interval` (5s), `timeout` (3s),
  `retries` (10). The `bot` service uses `depends_on: db: condition:
  service_healthy` so the bot waits for a ready DB.

### 5.5 Why `volumes: postgres_data:` is blank

The **top-level `volumes:` block is a declaration**, not the contents. Writing

```yaml
volumes:
  postgres_data:
```

means "a named volume called `postgres_data` exists; use the default local
driver." Docker picks the host location itself (under its data dir). You only
put config there (e.g. `driver`, `driver_opts`) if you need something special;
for a normal local volume there's nothing to configure. It's effectively an
empty mapping (`{}`).

Why declare it at all? Because the service references `postgres_data` by name;
the top-level declaration tells Compose "this is a managed named volume," not a
relative host folder path. Contrast with a **bind mount**, which *does* name a
host path (`./chroma_data:/app/chroma_data`).

### 5.6 Postgres vs SQL vs SQLite

Three different words people mix up:
- **SQL** — the *language* for querying relational databases (standard, like
  English).
- **Postgres (PostgreSQL)** — a *database server/engine* that speaks SQL. Runs
  as a service; clients connect over the network.
- **SQLite** — another SQL implementation: embedded, no server, stores
  everything in one portable `.db` file.

So the schema being "just SQL" is correct — **Postgres is not a different
paradigm, it's an engine that runs SQL**. The Postgres-specific parts of this
project are:
- The **server model**: Postgres runs in the `db` container and the bot connects
  over TCP (port 5432), rather than opening a single file.
- **Dialect**: `BIGINT GENERATED ALWAYS AS IDENTITY`, `TIMESTAMPTZ`, `now()`,
  `REFERENCES ... ON DELETE CASCADE`, partial indexes, `RETURNING id`.
- **Plumbing**: the `psycopg` driver and `ConnectionPool` in `app/db.py`.

The storage is a directory inside the container's volume, not a single `.db`
file you can copy around.

### 5.7 Why Postgres (and not SQLite) here

- The project's learning goal includes real backend ops (roles, backups,
  migrations) and it opens a path to `pgvector` later (which could replace
  ChromaDB).
- SQLite would be perfectly sufficient for one user, but teaches less and is
  less representative of what a deployed backend looks like.
- The database is **optional** for the bot: if `DATABASE_URL` is unset, the bot
  runs without analytics.

### 5.8 `.env`, `config.py`, and `paths.py`

These three are **data → reader → helper**:

- **`.env`** — a flat `KEY=value` file of per-machine **data/secrets**
  (Telegram token, LLM key, DB URL). Never committed (gitignored). Agents are
  denied access to it in `opencode.json`.
- **`app/config.py`** — the **code** that reads `.env` via `pydantic-settings`,
  validates types, applies defaults, and exposes one typed `settings` object.
  It is the only module that reads `.env`; everyone else imports `settings`.
- **`app/paths.py`** — a tiny **helper on top of `settings`**: turns
  `settings.data_dir` into a `Path`, creates the directory if missing, and returns
   file locations with `data_path("chat_id.txt")`. It centralizes "where do mutable
  files live" and honors `DATA_DIR` (important for Docker volumes).

#### How pydantic `Settings` actually works (the "why redefine it?" question)

The class body is **not** the values — it's the **schema**: which keys exist,
their **types**, and their **defaults**.

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    telegram_token: str            # required (no default)
    llm_model: str = "openai/gpt-oss-20b"   # default if absent
    session_gap_minutes: int = 15  # coerced from the string "15"
```

When `settings = Settings()` runs (at import time):

1. pydantic-settings reads `model_config` to learn **where** to look
   (`env_file=".env"`). `model_config` is **loader configuration**, not data.
2. It loads `.env` into key/value text pairs.
3. For each declared **field**, it looks up the matching env var
   (**case-insensitive** by default): field `telegram_token` ← `TELEGRAM_TOKEN`.
4. It **coerces/validates** the text to the declared type (e.g. `"15"` → `15`).
   Invalid values raise an error at startup.
5. Missing key → use the declared default. Missing **required** key (no default)
   → validation error.
6. Result is a normal object: access values as `settings.telegram_token`,
   `settings.llm_model`, etc. The literals in the class are **fallbacks**, not
   live config.

Why not `model_config.attribute`? `model_config` configures *how loading works*
(env file, encoding, extra-key handling). It never holds your values. Values live
on the instance: `settings.<field>`.

Why the name overlap with `.env`? `.env` is **untyped text**; pydantic has no
way to know which keys you want, their types, which are required, or what the
defaults should be. The class is the **contract**; `.env` is the **data**; the
overlapping names are the binding. `extra="ignore"` is what lets `.env` contain
Compose-only keys like `POSTGRES_*` without failing.

### 5.9 `paths.py` / `DATA_DIR` and why it matters for Docker

`DATA_DIR` defaults to `.` (the **current working directory**) and is used for
all mutable files:

- `chroma_data/` (vector memory)
- `chat_id.txt` (scheduler target chat)

Because these are cwd-relative, running `python -m app.bot` from the project
root keeps them at the root. In Docker, you'll set `DATA_DIR` to a mounted volume
path so this data survives container rebuilds. `schema.sql`, by contrast, is
**code-adjacent** (found via `Path(__file__)`), so it lives next to `db.py`.

### 5.10 RAG, embeddings, vector databases, Chroma, FastEmbed

**RAG = Retrieval-Augmented Generation.** Instead of relying only on the LLM's
trained knowledge or the current chat, you **retrieve relevant past text** and
feed it into the prompt as context. Here, past exchanges are recalled
semantically to inform replies and avoid topic repetition.

**Embedding** = turning text into a list of numbers (a vector) such that
semantically similar texts get similar vectors. This project uses
**FastEmbed** with the model `BAAI/bge-small-en-v1.5` to produce them.

**Vector database** = a store optimized to answer "which stored vectors are
closest to this query vector?" (similarity search), rather than exact matches or
`GROUP BY` aggregations. This project uses **ChromaDB** (persistent local store)
with **cosine** distance.

**How it works here** (`app/memory_store.py`):
- `add_exchange(...)` embeds `"User: …\nBot: …"` and stores it in the Chroma
  collection `conversations` with metadata (timestamp, topic, texts).
- `search_similar(query)` embeds your new message and asks Chroma for the
  nearest stored exchanges (default top-k = 5, `RAG_TOP_K`).
- `get_recent_exchanges(limit)` returns the newest stored exchanges. **Gotcha:**
  Chroma's `get(limit=…)` has no ordering guarantee, so the code fetches all,
  sorts by timestamp descending, then slices. Fine at single-user scale.
- Chroma persists under `DATA_DIR/chroma_data/`, so memory survives restarts
  even though the in-memory chat history does not.

**Why both Postgres and Chroma?** Different jobs: SQL for exact/chronological
analytics (`GROUP BY`, joins, ordering), vectors for semantic similarity. The
same content is stored twice on purpose (a deliberate double-write).

**When is memory saved?** Every successful reply generation creates one
message/reply entry, before Telegram sends that reply. Chroma is written first,
then Postgres analytics. This does not wait for `/bye`, an idle timeout, or the end
of a session. Sessions group exchanges for analytics and proactive context. `/start` and `/bye`
reset in-process history, not persistent exchanges. A Telegram delivery failure
can therefore leave a generated reply saved in the databases.

**Semantic reply recall versus proactive continuity:** replies search by the
meaning of your newest message. A proactive opener has no new user query, so
it reads the current chat's Postgres exchanges from the past 48 hours (excluding
future rows). An exchange is one user message and one bot reply. The query
selects up to three sessions and 24 exchanges total; turns without a session ID
are standalone. The newest sessions appear first, with turns in chronological
order inside each one.

The topic picker spends a combined 6,000-character transcript budget on the
newest turns. It marks excerpts when the age cutoff, exchange limit, or text
budget leaves part of a session out. It also gets the five newest distinct
non-generic topic labels from the same chat and window. Timestamps are shown
in `TIMEZONE`. Ordinary Chroma reply search is unchanged and has no 48-hour
cutoff.

The model should use facts from user messages, not invent facts from prior bot
answers, prefer newer updates, and avoid re-asking about a situation already
resolved. A recent illness can prompt "Wie geht es dir jetzt?"; a newer statement
that you recovered should lead elsewhere. Without eligible exchanges, or if
Postgres is disabled or the query fails, the picker uses a neutral fresh-topic
prompt rather than reading personal context from Chroma. This matters: an
initial live test produced a health check even with no recent illness data,
simply because the instructions contained a health-check example.

The topic prompt gets up to five questions from the past 48 hours. It merges
Postgres delivery history with recent in-memory sends, so it can still see
questions after a restart. The latest one may be acknowledged briefly if
no user message followed; the bot should not assume it was read or repeat
the same question. The current Chroma collection remains single-owner/shared: its
exchange metadata has no chat ID. Per-chat prompt history is not multi-user
isolation for persistent vector memory.

**How to check RAG:** distinguish storage, retrieval, and generation. A plausible
reply might come from in-memory history, not vector recall. Reply logs now show
retrieved entry IDs and cosine distances (lower is closer, not a probability).
Proactive logs show how many session excerpts, exchanges, and sent questions
went into the prompt.

#### Lazy session summaries

The bot doesn't summarize after each turn, after `/end`, or at the instant
the idle window expires. When a check-in is due, it looks for the newest
eligible practice session that ended explicitly or reached the idle threshold.
Every exchange in that session must be within the same 48-hour window used for
recent context. A standalone check-in with no user exchange isn't a session.

The summary uses the newest 40 exchanges and up to 12,000 characters of
transcript text. It stores a short recap, topics, open follow-ups, and resolved
updates. `session_summaries` saves the source exchange IDs and timestamps,
whether the input was an excerpt, and a fingerprint of that input. If the
input matches on a later check-in, the bot reuses the saved summary after
restart too. Changed input triggers regeneration on demand.

This adds at most one model call to a check-in. If the summary lookup,
generation, or save fails or doesn't finish within 12 seconds, the bot uses
the recent raw turns. A newer user message takes precedence over the summary.
The Postgres row can support future dashboard browsing; exchange counts,
corrections, and reply rates still come from the original records.

For a direct retrieval inspection, open Python inside the running bot container:

```bash
docker compose exec bot python
```

Then enter:

```python
from app.memory_store import MemoryStore
memory = MemoryStore()
memory.count()
matches = memory.search_similar("Mir geht es noch nicht besser")
[(m["id"], round(m["distance"], 4), m["metadata"]["user_message"]) for m in matches]
```

This embeds a query and reads existing entries; it does not add a conversation.
On 2026-12-08, the saved illness exchange ranked first for "Ich bin krank"
(0.3149), "Mir geht es noch nicht besser" (0.3374), and "How am I feeling?"
(0.5164). These are small-sample checks: with four entries and top-k five, all
entries are returned, so ranking is more informative than simple inclusion.
The English-focused embedding model remains a quality limitation for German.

### 5.11 LLMs: reviewer, converser, topic; prompts, JSON, tokens, temperature

**Two-stage pipeline per message:**
- **Reviewer** (`reviewer_temperature` ≈ 0.3, lower = more deterministic):
  analyzes your German, returns **JSON** with `topic`, `has_errors`, and an
  `errors[]` array. Each error has `original`, `corrected`, `type`
  (minor/major), `category` (articles/verb_conjugation/case/word_order/
  preposition/vocabulary/spelling/other), and German/English explanations.
  It sees the last ~6 messages for context, but reviews only the newest user
  message. A mistake repeated in that new message still counts.
- **Converser** (`converser_temperature` ≈ 0.7, more natural): writes the reply.
  It gets retrieved memory, the recent history, and — **only when there are
  errors** — the reviewer's analysis, so it can weave in corrections. It sees up
  to 20 messages.

**Follow-up explanations:** `ConversationManager._latest_reviews` retains one
usable correction per chat: the source user sentence plus the parsed errors,
including German/English explanations. A clean English follow-up does not erase
it. When the current message has no reported errors, this reference is added to
the converser prompt with an explicit historical label. The model is told to use
it only for a relevant follow-up, explain actual changed words, and ignore it
when the topic changes. This anchors an English explanation to the review rather
than asking the converser to reconstruct the grammar analysis from chat text.

A newer correction replaces this reference. `/start` and `/bye` clear it along
with conversation history, and a process restart loses it. It is not loaded from
Postgres or Chroma. Historical errors are not copied into the current exchange's
analytics, so asking for clarification does not double-count a mistake. This
grounding improves consistency but does not independently verify the reviewer.

**Reviewer JSON reliability:** models sometimes wrap JSON in a Markdown code
fence or put prose around it. `_parse_json_object()` accepts those wrappers as
well as raw JSON. The parsed review is serialized consistently before being
passed to the converser, so spaces in JSON do not decide whether corrections
are included. Empty or malformed output logs a warning and the conversation
continues without a usable review; it does not prove that the German was correct.
Such exchanges can still be saved with `has_errors=false` and no error rows.
These fixes do not backfill old records or recover an empty model response.

**Telegram formatting:** `reply_text()` currently sends plain text. Markdown
markers would appear literally, and Telegram's formatting modes do not support
Markdown tables anyway. The converser prompt therefore asks for short plain-text
paragraphs or simple numbered lists, without tables, headings, or bold markers.
This is a model instruction, not a rendering/conversion layer; verify the result
on a phone when changing prompts or models.

**Topic generator** (temperature 0.8): produces one or two short German sentences
for a proactive nudge. Timestamped recent exchanges support a personal follow-up;
without usable recent context it gets a neutral fresh-topic prompt. Recently sent
questions help it avoid repeating an unanswered check-in (see §4.4 and §5.10).

**Prompts** (`app/prompts.py`) are just strings; the builders assemble a list of
`{"role": ..., "content": ...}` messages. `REVIEWER_SYSTEM`/`CONVERSER_SYSTEM`
are f-string templates that insert your `GERMAN_LEVEL`.

**Tokens** are chunks of text the model reads (input) and writes (output);
`llm_calls` records them for cost/usage analytics. **Temperature** controls
randomness: low = focused, high = creative/varied.

**Provider abstraction** (`app/llm_client.py`): both providers implement the
same `LLMClient` interface (`chat`/`async_chat`), so the rest of the app doesn't
care which is used. Note the intentional difference:
- `GroqClient` uses OpenAI's newer **`responses` API** (`input=`/`instructions=`).
- `OpenAIClient` uses **`chat.completions`**.
Do not "unify" them unless intentional.

### 5.12 Async, `asyncio.to_thread`, and connection pooling

The bot is **asynchronous**: Telegram and HTTP calls are `async`, so while waiting
on the network the program can handle other work. The main coroutine is
`process_message`.

Two LLM calls per message are made **sequentially** (reviewer must finish before
the converser uses its output), each `await`ed.

**psycopg is synchronous**, so `AnalyticsStore`'s public methods are `async` but
delegate the blocking work to a thread via `asyncio.to_thread(...)`. This keeps
the event loop responsive. Analytics failures are caught and logged as warnings
so a DB problem never blocks a reply.

**Connection pooling**: opening a new database connection per query is slow. A
`ConnectionPool` (min 1, max 4) keeps a few connections ready and reuses them.
If Postgres goes down and returns, the pool reconnects.

### 5.13 Telegram: polling vs webhook

Set by `BOT_MODE`:
- **Polling** (default locally): the bot repeatedly asks Telegram "any new
  messages?" (`getUpdates`). Simple; no public URL needed.
- **Webhook:** Telegram starts the connection and **posts** updates to a
  public HTTPS endpoint. Caddy or an outbound tunnel can route that request
  to the Lenovo. A separate `WEBHOOK_SECRET` verifies Telegram's request
  header; the bot token stays out of the webhook URL. See §9.6.

### 5.14 Scheduler, job queue, timezone

`python-telegram-bot[job-queue]` wraps APScheduler. `run_once` registers a Python
callback for a specific timestamp inside the bot process. Registering it makes
no Telegram or LLM call. There is only one pending job: every replacement
removes the old timer, and an already-running callback checks its identity
again before sending.

The plan is **last successful send + `SESSION_GAP_MINUTES` + a random
waking-hours delay**. The first wait is elapsed time; only the random delay
pauses overnight. For a `09:00`–`22:00` window, if the quiet period ends at
`21:30` and the bot draws 90 minutes, its check-in is due at `10:00` the next
day: 30 minutes tonight, 60 tomorrow. It schedules directly at that time
instead of checking every 30 minutes. `ZoneInfo` defines the local window
(`Europe/Berlin` by default), with UTC instants for scheduling and persistence.

APScheduler's timer is in memory. `proactive_schedule.next_run_at` saves the
pending plan in Postgres, so startup can recreate the timer. Missed times are
not sent as catch-up messages. `/next` and the `Next proactive check-in` log
show local time. If analytics is disabled or the schedule write fails, the
current process can still schedule, but the pending time may not survive restart.

### 5.15 Sessions heuristic & nudge linking

**Sessions**: Telegram gives no "session start/end" events. Postgres groups
practice by chat using `SESSION_GAP_MINUTES` (default 30). On the next ordinary
message, a gap at least that long closes the previous session at its idle
boundary and starts a new row. `/end` records the close explicitly and the
next ordinary message gets a new session even if it arrives immediately.
A proactive question alone doesn't count as user practice. Session boundaries
are useful for grouping exchanges on a dashboard; they are not time spent
actively studying and do not clear chat memory.

**Nudge linking**: when the bot sends a proactive message, it inserts a
`proactive_messages` row. When you next reply, `mark_proactive_replied` credits a
nudge only if it is the latest unreplied one sent before your reply **and** no
exchange exists after its `sent_at`. This avoids falsely crediting an ignored
nudge to a later unrelated message.

### 5.16 Database indexes (primary, composite, partial)

An **index** is like a book's index: it lets the DB jump to relevant rows
instead of scanning everything. **Primary keys** give you one index on `id`, but
real queries filter/sort on other columns (`chat_id`, `created_at`, `category`,
`role`), which need their own indexes.

- **Composite index** `(chat_id, created_at DESC)`: column **order matters**;
  optimized for "this chat, newest first." Also helps queries on `chat_id`
  alone (leftmost prefix), but not on `created_at` alone.
- **Partial index** `(chat_id) WHERE replied_at IS NULL`: indexes only unreplied
  nudges — the common query — so it's smaller/faster.
- **Cost**: indexes speed reads but add a little write cost and disk. Negligible
  at this scale; added for correctness of intent and habit.
- **Foreign keys** (`exchange_id` → `exchanges.id`) enforce referential
  integrity. `ON DELETE CASCADE` deletes child rows (errors, llm_calls) when
  their exchange is deleted; `ON DELETE SET NULL` (sessions, proactive) keeps the
  child but clears the link.

### 5.17 Reverse proxy, HTTPS, Caddy (Phase 4)

A **reverse proxy** sits in front of your app, terminating public HTTPS and
forwarding to your private service. With direct hosting this would be
`Caddy (443 public) → bot container (8443 private)`. Caddy can obtain and renew
HTTPS certificates automatically when DNS and public routing are in place.
A managed tunnel can provide public HTTPS instead (see §9.6).

### 5.18 Provider-agnosticism

Any deploy artifact (Docker, docs) should not hard-code one vendor, so others can
self-host on any VPS/Docker host. The LLM provider is chosen via `LLM_PROVIDER`
(`groq`/`openai`); swap keys/model in config, not code.

---

## 6. The database (tables & data model)

Applied at `AnalyticsStore` startup from `app/schema.sql`. Table/index creation
and the additive `sessions.ended_at` change are safe to re-run against an
existing database.

| Table | One row per… | Key columns | Purpose |
| --- | --- | --- | --- |
| `sessions` | practice session | `chat_id`, `started_at`, `last_activity_at`, `ended_at` | Group exchanges by session |
| `exchanges` | user message + bot reply pair | `session_id`, `user_message`, `bot_reply`, `topic`, `has_errors`, `latency_ms`, `created_at` | Core conversation log |
| `errors` | individual mistake in an exchange | `exchange_id`, `category`, `severity`, `original`, `corrected`, German/English explanations | Mistake tracking by type/severity |
| `llm_calls` | one LLM API call | `exchange_id`, `role` (reviewer/converser/topic), `model`, `input_tokens`, `output_tokens`, `latency_ms` | Cost/performance analytics |
| `proactive_messages` | one scheduled nudge | `topic_text`, `sent_at`, `replied_at`, `reply_exchange_id` | Nudge effectiveness (sent vs replied) |
| `proactive_schedule` | one pending check-in per registered chat | `chat_id`, `next_run_at` | Restore the timer and expose the next run to a future dashboard |
| `session_summaries` | one cached summary per eligible closed session | `session_id`, `summary`, source range and fingerprint, `generated_at` | Proactive context and future practice-history browsing |

Notes:
- IDs use `BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY`.
- Timestamps are `TIMESTAMPTZ` stored in UTC.
- `exchanges.session_id`, `errors.exchange_id`, etc. are foreign keys with
  `CASCADE`/`SET NULL` as appropriate.
- `llm_calls.exchange_id` is nullable because topic-generation calls aren't tied
  to an exchange.

---

## 7. Configuration reference

Loaded by `app/config.py` from `.env` (copy `.env.example`). Highlights:

| Key | Meaning | Default |
| --- | --- | --- |
| `TELEGRAM_TOKEN` | Bot token from @BotFather | required |
| `LLM_PROVIDER` | `groq` or `openai` | `groq` |
| `LLM_MODEL` | Model id | `openai/gpt-oss-20b` |
| `LLM_API_KEY` | Provider API key | required |
| `LLM_BASE_URL` | Provider base URL | Groq URL |
| `GERMAN_LEVEL` | Level injected into prompts | `A1-A2` |
| `RAG_TOP_K` | Similar exchanges retrieved | `5` |
| `RAG_COLLECTION_NAME` | Chroma collection name | `conversations` |
| `EMBEDDING_MODEL` | FastEmbed model | `BAAI/bge-small-en-v1.5` |
| `TIMEZONE` | Waking-hours timezone | `Europe/Berlin` |
| `DATA_DIR` | Root for mutable files | `.` |
| `DATABASE_URL` | Postgres DSN; unset = analytics off | unset |
| `SESSION_GAP_MINUTES` | Practice-session gap and proactive quiet period | `30` |
| `SCHEDULE_START_HOUR` / `END_HOUR` | Waking hours | `9` / `22` |
| `SCHEDULE_MIN/MAX_INTERVAL_MINUTES` | Proactive interval | `60` / `240` |
| `BOT_MODE` | `polling` / `webhook` | `polling` |
| `WEBHOOK_URL` / `WEBHOOK_PORT` | Webhook config | unset / `8443` |
| `REVIEWER_MODEL` / `REVIEWER_TEMPERATURE` | Reviewer overrides | unset / `0.3` |
| `CONVERSER_TEMPERATURE` | Converser creativity | `0.7` |
| `POSTGRES_USER/PASSWORD/DB` | Compose only (ignored by app) | `language_buddy` |

Reminder: **never** read/write `.env` directly (agents are denied it). Change
`.env.example` and ask the owner to apply changes to `.env`.

---

## 8. Running it locally

```powershell
# Windows (PowerShell), from the project root
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# copy .env.example to .env and fill TELEGRAM_TOKEN + LLM_API_KEY
docker compose up -d db          # Postgres for analytics (needs Docker)
python -m app.bot                 # polling mode by default
```

Or double-click `run_bot.cmd` on Windows; on Linux Mint use `./run_bot.sh`
(after `source .venv/bin/activate`).

Analytics is optional: with `DATABASE_URL` unset, the bot runs without it. If
set but Postgres is unreachable **at startup**, it fails fast; runtime DB
failures only log warnings.

First run downloads the embedding model (~80 MB) via FastEmbed.

---

## 9. How Docker is used to deploy

The bot runs on the Lenovo using Telegram webhooks through ngrok. The original
polling migration worked, and the later webhook cutover verified that the
tunnel, bot, and pending schedule all came back after a reboot. The portfolio
is a separate future service. For the complete command sequence on a
replacement machine, use [MIGRATION_LOCAL](MIGRATION_LOCAL.md).

### 9.1 Hardware and Ubuntu installation (complete)

- Second-hand Lenovo V520s (type 10NM), Intel Core i3-7100,
  8 GB DDR4 RAM, and Gigabit Ethernet. A spare 256 GB SanDisk SATA SSD with
  Windows 10 was used to verify the machine, then wiped for Ubuntu Server
  24.04 LTS. The bot calls an external LLM API; it needs no dedicated GPU.
- On the Windows PC, download the [Ubuntu Server](https://ubuntu.com/download/server)
  AMD64 ISO (also correct for Intel). In balenaEtcher, use **Flash from file**,
  select the installer USB, and let it flash and validate. This erases the USB;
  cancel any Windows prompt to format it afterward.
- Connect Ethernet, a monitor, and a keyboard. Boot the Lenovo with **F12**,
  pick the UEFI USB entry, and select **Try or Install Ubuntu Server**. For this
  setup, use the standard server install, DHCP on wired Ethernet, no proxy,
  and the default package mirror. Create a hostname and a local user. Select
  **Install OpenSSH server**; no featured snaps are required.
- Guided storage used the whole **SanDisk SSD** with LVM. The installer reported
  238.474 GiB for the nominal 256 GB disk. The Kingston 57.734 GiB device was
  the installer USB. The default root logical volume (`ubuntu-lv`, mounted at
  `/`) was 100 GiB, leaving roughly 135 GiB free in `ubuntu-vg`. In **Used
  devices**, edit `ubuntu-lv` and allocate the available capacity (roughly
  235 GiB); keep ext4 and mount point `/`. Leave `/boot` and `/boot/efi` in
  place. The SSD/LVM group disappearing from **Available devices** is expected
  once there is no more space to allocate. Confirm the wipe only after checking
  the SSD is the intended target.
- The **Installation complete!** heading and **Reboot Now** button indicate
  success, even if the last visible log line is a Subiquity step such as
  `subiquity/Late/run_user_supplied`. Choose **Reboot Now** and remove the USB
  when prompted. The owner logged in successfully after reboot.

### 9.2 SSH, updates, and reboot (complete)

Run `hostname -I` on the Lenovo to find its LAN address. From Windows
PowerShell on the same network, connect with:

```powershell
ssh yourusername@192.168.x.x
```

Replace the placeholders with the Ubuntu username and LAN IP. On the first
connection, confirm the server's host key; password entry shows no characters.
After connecting, the owner ran:

```bash
sudo apt update
sudo apt upgrade
sudo reboot
```

The reboot disconnects SSH; reconnect once the server is back. The monitor can
stay at the text login prompt: SSH and system services run without anyone
logging in locally. A router DHCP reservation and SSH keys are useful later;
neither was confirmed during this setup.

### 9.3 Docker Engine and Compose (complete)

The server uses Docker Engine and the Compose plugin from
[Docker's official Ubuntu APT repository](https://docs.docker.com/engine/install/ubuntu/).
Run these commands over SSH on Ubuntu:

```bash
sudo apt update
sudo apt install ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
```

Add the repository with this full block, including the final `EOF`:

```bash
sudo tee /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
```

```bash
sudo apt update
sudo apt install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker run --rm hello-world
sudo docker compose version
```

The APT source tells Ubuntu where to get Docker packages and which key to use
to verify them. `enable --now` enables startup at boot and starts the service
immediately. The owner confirmed both Docker checks passed. Server commands
use `sudo`; no Docker group membership change was required.

### 9.4 How the app is packaged (complete)

1. **`Dockerfile`** — the recipe for the bot image:
   - `FROM python:3.10-slim` — small Debian base with Python 3.10.
   - `RUN apt-get install libgomp1` — the one OS library `onnxruntime` needs.
   - `COPY requirements.txt` + `RUN pip install -r requirements.txt` — done in a
     **separate layer** so dependency installs are cached and not redone when
     only code changes.
   - `COPY app ./app` — copies our package only.
   - `CMD ["python", "-m", "app.bot"]` — same entrypoint as local.
   - `FASTEMBED_CACHE_PATH=/data/fastembed_cache` — puts the model cache on our
     volume so it isn't re-downloaded on every rebuild.
   Build with `docker build -t <name> .`.
2. **Run the stack with Compose** — the `bot` service:
   - `build: .` — build from the `Dockerfile` (vs `image:`, which pulls a
     prebuilt image).
   - `depends_on: db: condition: service_healthy` — wait for Postgres to be ready.
   - `env_file: .env` — inject config as environment variables, so secrets are
     never baked into the image. With no `.env` file *inside* the image,
     pydantic reads these process env vars instead.
   - `environment:` overrides — `DATABASE_URL` host becomes `db` (the service name
      on the Docker network), `DATA_DIR=/data`, `TZ=Europe/Berlin`. Compose's
      `environment:` entries override values from the service's `env_file`.
   - `volumes: bot_data:/data` — one volume holding `chroma_data/`,
      `chat_id.txt` and `fastembed_cache/`, so memory/data survive
     container recreation.
   - `postgres_data` holds Postgres separately. The `db` service's published
     port is bound to `127.0.0.1:5432` on the host; the bot reaches `db` over
     the Compose network.

### 9.5 App and data migration (complete)

Git carried the application code, `.env` supplied the credentials, and two
backups moved the data. A logical `pg_dump` preserved analytics; a `tar` archive
from the stopped bot preserved `chroma_data/` and `chat_id.txt`. Both were
transferred over SSH and restored before starting the new poller, with the old
bot stopped. The embedding cache could be rebuilt and the old logs weren't
needed. Telegram replies and reboot recovery were verified on Ubuntu.

The first Telegram test failed with a Groq `401 Invalid API Key` after Chroma
retrieval succeeded. Correcting `.env` and recreating the bot container fixed it.
A restart alone doesn't reload the environment file. See
[MIGRATION_LOCAL](MIGRATION_LOCAL.md) for the full procedure and troubleshooting.

For regular use, run these from the project directory. On the Lenovo, prefix
the commands with `sudo` and use both Compose files for `up` so Docker preserves
ngrok's loopback port. The table shows the Lenovo commands without `sudo`;
for local polling, omit both `-f` options.

| Action | Command |
| --- | --- |
| Start the bot and its database in the background | `docker compose -f docker-compose.yml -f docker-compose.ngrok.yml up -d bot` |
| See what is running | `docker compose ps` |
| Stop it and keep the data | `docker compose stop` |
| Stop only the bot | `docker compose stop bot` |
| Restart the bot with the existing image | `docker compose restart bot` |
| Rebuild after a code change | `docker compose -f docker-compose.yml -f docker-compose.ngrok.yml up -d --build bot` |

Closing SSH leaves detached containers running. Compose's `restart:
unless-stopped` policy brings running services back when Docker restarts;
explicitly stopped services stay stopped. Avoid `docker compose down -v`
unless you intend to delete the volumes. Redact Telegram tokens from logs
before sharing.

Telegram `/start` saves the chat ID for proactive messages, resets in-memory
chat state, and sends a welcome message. It needs a running bot and does not
erase Chroma or Postgres. `/bye` resets the short-term state and says goodbye;
it does not disable proactive sends.

### 9.6 Domain, public HTTPS, and webhooks

The domain registration is independent of where the app runs. A future
portfolio can use `example.com` and the bot `bot.example.com`. You can buy one
domain, create separate DNS records, and route each hostname to its service.
No domain or inbound ports are needed for polling.

| Route | How Telegram reaches the home server | What to check |
| --- | --- | --- |
| Direct hosting with Caddy | Public DNS → home router → Caddy → private bot port | Public IPv4, a TCP 443 forward, and a public hostname. A free dynamic DNS hostname is public; dynamic DNS updates its address but can't make a blocked port reachable. |
| Outbound tunnel | Public HTTPS hostname → tunnel provider → connector on the home network → bot | A stable hostname supplied by the provider or configured on a domain you own. The connector opens the connection; no inbound router forwarding is needed. |

The Compose `webhook` profile adds Caddy and persists its certificate data.
Caddy forwards just `POST /telegram/webhook`; everything else gets 404.
On the Lenovo's current network, the direct HTTPS test timed out. The
outbound ngrok agent reached a dummy page from mobile data and is the chosen
route for the bot. `docker-compose.ngrok.yml` adds a loopback-only port
mapping: ngrok running on the Lenovo can reach the container at
`127.0.0.1:8443`, but another LAN device cannot reach that address on the
Lenovo. ngrok handles public HTTPS; python-telegram-bot still checks the
webhook secret. The `language-buddy-ngrok` systemd service runs the tunnel
without an open SSH window. Its `--url` flag pins the assigned hostname,
which must match what the bot registers with Telegram. `systemd` starts the
tunnel on boot, while Docker starts the bot and Postgres. Live Telegram
replies and schedule recovery were verified after a reboot.
See [the runbook](MIGRATION_LOCAL.md#switching-the-lenovo-to-webhooks-with-ngrok).

The free ngrok hostname is enough for the bot. It does not provide branded
hostnames for multiple projects, and visitors to a portfolio would see a
browser notice. A future portfolio and its demos can use a separate domain
and custom hostnames without moving the containers or their data.

---

## 10. Design decisions & why

| Decision | Choice | Why |
| --- | --- | --- |
| Deploy target | Lenovo home server + Ubuntu + Docker | Reuse existing hardware; Compose stays portable |
| Telegram mode | Webhook on the Lenovo; polling remains the local default | The public endpoint delivers updates without the bot polling Telegram |
| Public HTTPS | Pinned ngrok hostname for the bot; optional direct Caddy | Inbound HTTPS timed out on the current network; ngrok delivery survived a reboot |
| Timezone | `Europe/Berlin` | Owner's wall clock; set `TZ` in container |
| Analytics DB | Postgres | Learning goal; opens `pgvector` path |
| Capture timing | Now, dashboard later | Accumulate history from day one |
| Dashboard tech | Streamlit (planned) | Pure Python, fastest to build |
| Data split | Postgres = analytics; Chroma = similarity | Each tool for its strength |
| Package layout | `app/` package, `python -m app.bot` | Clean imports, Docker-friendly |
| Config | pydantic-settings from `.env` | Typed, validated, defaults, secrets separated |

---

## 11. Known limitations & gotchas

- **In-memory chat history dies on restart** (Chroma persists; Postgres persists).
  Cold-start pulls a few recent exchanges from Chroma to compensate.
- **Embedding model is English-focused** (`bge-small-en`) while content is mostly
  German — a known quality limitation.
- **Single chat only**: `chat_id.txt` holds one target chat (personal scale).
- **No migration framework yet**: startup uses idempotent SQL. The scheduler
  upgrade adds `sessions.ended_at` and `proactive_schedule` without recreating
  the data volume.
- **`get(limit=…)` has no ordering guarantee** in Chroma — always sort client-side
  for "recent."
- **Groq retires models**: `llama-3.1-8b-instant` is gone; default is
  `openai/gpt-oss-20b`. If a model 404s, list models and update `LLM_MODEL`.
- **Token-normalization differences**: Groq Responses (`input/output_tokens`) vs
  OpenAI Chat Completions (`prompt/completion_tokens`).
- **Console logs:** `docker compose logs --tail=100 bot` reads Docker's
  rotating logs. Bot and Caddy each keep up to three 10 MB files. The app
  suppresses routine `httpx` access logs; legacy `bot.log` and older Docker
  logs can contain Telegram URLs with the bot token.
- **Windows symlink warnings** from Hugging Face/FastEmbed cache are harmless.
- **Docker not always running** locally: with `DATABASE_URL` set, startup fails
  fast until `docker compose up -d db` succeeds.

---

## 12. Glossary

- **API** — how one program calls another (here: Telegram's and the LLM's HTTP APIs).
- **Async / `asyncio`** — cooperative concurrency; while awaiting I/O, other work runs.
- **Bind mount** — mounting a specific host folder into a container.
- **Connection pool** — a small set of reusable DB connections.
- **Container** — a running instance of an image.
- **Cosine distance** — a similarity measure between vectors (used by Chroma).
- **Embedding** — numeric-vector representation of text capturing meaning.
- **Foreign key** — a column referencing another table's primary key.
- **Healthcheck** — a command used to decide if a container is ready.
- **HTTPS** — encrypted HTTP; required by Telegram webhooks.
- **Idempotent** — safe to run repeatedly with the same effect.
- **Image (Docker)** — a frozen, read-only app+environment snapshot.
- **Index (DB)** — a lookup structure that speeds up queries.
- **LLM** — Large Language Model (e.g. via Groq/OpenAI).
- **Migration** — a versioned, automated schema change.
- **Named volume** — Docker-managed persistent storage.
- **Partial index** — an index covering only rows matching a condition.
- **Polling / webhook** — two ways a bot receives Telegram updates.
- **Prompt** — the text/instructions sent to an LLM.
- **psycopg** — the Python driver for Postgres.
- **RAG** — Retrieval-Augmented Generation; feed retrieved context into the prompt.
- **Reverse proxy** — a front server that terminates HTTPS and forwards to the app.
- **Session (here)** — a run of activity inferred from message gaps.
- **SQL / Postgres / SQLite** — language / server engine / embedded engine.
- **Temperature** — LLM randomness dial.
- **Token** — a chunk of text; used for LLM input/output and cost.
- **Vector database** — a store optimized for similarity search over embeddings.
- **Volume** — persistent storage that outlives containers.
- **Waking hours** — the 9–22 window (timezone-aware) for proactive messages.

---

## 13. Questions & Answers log

Each entry: the question the owner asked, and where the answer lives. New
questions must be appended here (and their answers folded into the doc).

| # | Question | Answered in |
| --- | --- | --- |
| 1 | What is Docker for, why did we add it, how is it used to deploy? | §5.1, §9 |
| 2 | Walk through each `docker-compose.yml` term. | §5.4 |
| 3 | Why is `volumes: postgres_data:` blank? | §5.5 |
| 4 | Do we need a separate Dockerfile, or is compose enough? What's the difference? | §5.3 |
| 5 | Is Docker set-once-and-forget, or constantly revisited? | §5.3 (last paragraphs) |
| 6 | How does the bot connect to the DB inside Docker? | §4.1, §5.4 |
| 7 | Why does the embedding cache need its own volume? | §5.2, §9 |
| 8 | The schema looks like plain SQL — where's Postgres? Is it added later? | §5.6, §5.7 |
| 9 | How are `.env`, `config.py`, and `paths.py` connected? Why both `.env` and paths? | §5.8, §5.9 |
| 10 | Why does `Settings` redefine things already in `.env`? Why not `model_config.attribute`? How does pydantic Settings work? | §5.8 (sub-section) |
| 11 | How does the bot work overall; how do the files connect; one exchange flow? | §3, §4 |
| 12 | How should the repo be organized into folders? | §3, `docs/TIMELINE.md` (repo reorg) |
| 13 | Why did the correction explanation look badly formatted in Telegram? | §5.11: plain-text replies display Markdown literally; tables are unsupported. |
| 14 | Why did the chat model change when leaving Plan mode? | The owner found a different model configured on OpenCode's Build agent. Agent selection can change the configured model; compaction summarizes context and was not the cause here. |
| 15 | Was the incorrect English grammar explanation a model problem? | §5.11: the saved reviewer explanation was correct, but the converser invented a confused extra claim. Follow-ups now receive the latest structured correction as reference; this reduces drift without guaranteeing correctness. |
| 16 | Is RAG working, and why didn't the next proactive question remember that I was sick? | §5.10 and §4.4: storage and direct retrieval were verified; the old proactive path received topic labels only. It now receives recent timestamped exchange text. |
| 17 | When is a conversation saved? | §4.3 and §5.10: each generated message/reply pair is saved immediately, before Telegram delivery, not at conversation end. |
| 18 | How do I start and stop the server, and what does Telegram `/start` do? | §9.5: Compose controls the process; `/start` sets the proactive destination and resets short-term chat state. |
| 19 | Can I use a spare PC instead of a VPS, and how do I set it up? | §9.1–§9.5: hardware, Ubuntu, SSH, Docker, and app migration. |
| 20 | Can webhooks work at home, and how would a domain work for the bot and portfolio? | §5.13 and §9.6: a public HTTPS hostname can reach the home server directly or through an outbound tunnel. |
| 21 | Why didn't restarting the server send a proactive message? Can I see the next scheduled time? | §5.14: the new scheduler restores or creates a future plan instead of sending at startup. Use `/next` or the logs. |
| 22 | What is a session gap, and how do I end a conversation? | §5.15: the gap groups practice for analytics and defines the quiet period. `/end` closes it now without clearing memory. |
| 23 | Why not use Postgres or whole sessions for proactive context? | §5.10: Postgres provides chat-scoped session excerpts plus a summary of one eligible closed session. |
| 24 | When does a session get summarized? | §5.10: lazily, when a proactive check-in first needs it. `/end` and the idle boundary don't trigger a summary call. |
| 25 | How does ngrok keep running after SSH closes, and how do we keep the URL fixed? | §9.6: systemd runs the agent independently of SSH. Pin its assigned hostname with `--url` and use the same address in the bot's `WEBHOOK_URL`. |

If anything here is still unclear, that means the doc needs expanding — note it
and update the relevant section.

---

## 14. What's not covered yet (deferred topics)

These are intentionally not explained in depth yet because they aren't built or
finalized. When implemented, add a detailed section (what it is, tools, how it
works) and update this list:

- **Recurring off-host backups** — deferred, low priority. The one-time
  transfer and restore are documented in [MIGRATION_LOCAL](MIGRATION_LOCAL.md).
- **Portfolio hosting and optional VPS provisioning** — separate future work.
- **Streamlit analytics dashboard** (Phase 5) — SQL views for streaks, error
  rates, nudge effectiveness.
- **Schema migrations (Alembic)** — versioned schema changes.
- **`pgvector` consolidation** — replacing ChromaDB with vectors inside Postgres.
- **Testing/lint/typecheck tooling** — none yet by design.
