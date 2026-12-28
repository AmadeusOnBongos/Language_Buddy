# AGENTS.md

Project guide for AI agents (and humans) working on **Language_Buddy**. Read this before making changes so you start up to speed without re-exploring everything.

## What this is

A Telegram bot that helps the owner practice German (A1–A2 level). It does two things:

1. **Converses** — the user writes in German, the bot replies like a friendly language partner, and a separate "reviewer" step quietly checks the user's messages for grammar/word-choice errors and folds corrections into the conversation.
2. **Proactively messages** — on a random schedule during waking hours (default 9:00–22:00), it sends a German topic/question to keep the user in the habit of daily practice.

Origin/purpose: built for the Gemma4 hackathon; also a vehicle to learn LLMs, RAG, and (now) backend deployment. Learning-oriented: the owner wants the project built **incrementally**, not all at once.

## Current status

### Done and working locally
- Telegram bot core (`bot.py`): `/start`, `/bye`, `/end`, `/next`, free-text handling.
- Two-stage LLM pipeline per message (`conversation.py`):
  1. **Reviewer** — parses the user's message for errors, returns JSON (`topic`, `has_errors`, `errors[]` with German + English explanations).
  2. **Converser** — builds a natural German reply, injecting corrections (mainly for major errors) and past context.
- RAG memory (`memory_store.py`): ChromaDB (persistent under `DATA_DIR/chroma_data/`) + FastEmbed embeddings (`BAAI/bge-small-en-v1.5`); semantic search of past exchanges (top-k = `rag_top_k`, default 5).
- Analytics capture (`db.py` + `schema.sql`): Postgres `db` service in `docker-compose.yml`; tables `sessions`, `exchanges`, `errors`, `llm_calls`, `proactive_messages`. `AnalyticsStore` is psycopg v3 + `ConnectionPool`, with sync internals wrapped in `asyncio.to_thread`. Reviewer `errors[]` and per-call model/token usage are persisted; capture failures only log a warning and never block a reply.
- LLM clients (`llm_client.py`): `GroqClient` (default) and `OpenAIClient`, behind a common `LLMClient` interface, selected by `LLM_PROVIDER`.
- Config via pydantic-settings from `.env` (`config.py`).
- Scheduler (`scheduler.py`): one pending job for the chat registered with `/start`. After a successful reply or proactive send it waits for `SESSION_GAP_MINUTES` (30 by default), then spends a random 60–240 minutes inside waking hours, carrying any remaining delay into the next window. Incoming text cancels before reply generation; `/end` skips the idle period; `/next` and logs report the scheduled local time. Postgres keeps `proactive_schedule.next_run_at` separate from delivery history. Startup restores a future plan or schedules a fresh wait, with no immediate send.
- Webhook + polling modes both wired (`BOT_MODE`). Webhooks use `/telegram/webhook` and a separate `WEBHOOK_SECRET` checked by python-telegram-bot.
- Phase 1 tidy-up (done): `get_recent_exchanges()` ordering fixed (fetch all → sort by timestamp → slice); `TIMEZONE` setting added (default `Europe/Berlin`, scheduler uses `ZoneInfo` + testable `is_waking_hours()`); `main.py` deleted; `run_bot.sh` fixed (`.venv`, strict mode, `exec`); `run_bot.ps1` + `run_bot.cmd` (double-click launcher for Windows) added; `requirements.txt` pinned; local `.venv` rebuilt; clean boot + scheduler firing verified in polling mode.
- Reply/reviewer fixes (2026-12-08): converser prompted for short plain-text Telegram replies (no Markdown/tables); reviewer scopes errors to the newest message. `_parse_json_object()` accepts raw/fenced JSON or a JSON object surrounded by prose; empty/invalid reviewer output logs a warning. Parsed reviews are normalized before forwarding to the converser. Live error capture verified: exchange #3 saved `meinem Freunden` → `meinen Freunden` as a minor case error. Owner confirmed improved layout, although the model still sometimes emits Markdown markers.
- Follow-up explanation grounding (2026-12-08): latest usable correction and source sentence retained per chat in `_latest_reviews`. Clean/invalid follow-up reviews preserve it; new corrections replace it; `/start`, `/bye`, and process restart clear it. Converser receives it as historical reference only when no current error review exists, and is instructed to explain actual changes using the stored explanations. Mocked isolation/reset/no-duplicate-capture checks passed; one live English explanation was correct. Fresh phone follow-up verification pending.
- Proactive topic context uses Postgres exchanges for the registered chat within the past 48h (up to three sessions, 24 exchanges, and 6,000 characters of transcript text; missing session IDs are standalone turns). Includes the five newest distinct non-generic topic labels and recent sent questions with reply status. The prompt prefers unresolved follow-ups and newer updates; without usable Postgres exchange context it asks for a neutral opener. Chroma is still used for ordinary replies, which log retrieval IDs and cosine distances.
- Lazy session summaries: when preparing a due check-in, summarize at most the latest eligible closed practice session, only if not already cached for the same source. The entire session's exchange timestamps must fall inside the 48-hour window. Summary input uses the newest 40 exchanges and 12,000 characters, with excerpt status and source ranges saved in `session_summaries`. Validation, timeout, or store failure falls back to recent raw turns. No summarization during ordinary messages or `/end`; no dashboard UI or backfill.
- Dockerization (Phase 2B) is **done**: the Compose stack builds and runs, and live replies, error capture, proactive delivery, and persistence across container recreation were verified. The outstanding phone test of grounded explanations is application validation.
- Home deployment (Phase 3) is **done**. The Ubuntu Lenovo received the code, configuration, Postgres history, Chroma data, and saved chat ID. Telegram replies and reboot recovery were first confirmed in polling mode. See `docs/MIGRATION_LOCAL.md` for the repeatable setup and restore procedure.
- Home-server webhooks (Phase 4) are **live** through ngrok. The `language-buddy-ngrok` systemd service pins the assigned HTTPS hostname; the owner verified Telegram replies and `/next` schedule recovery after a reboot. Direct inbound TCP 443 timed out on the current network.

### Not done / planned (see roadmap at bottom)
- Phase 2A (analytics capture) is **done and verified**: schema, `AnalyticsStore`, reviewer `category`, token usage (`llm_calls`), session gap heuristic, proactive reply linking, `DATA_DIR` refactor, and the `db` compose service. Verified with synthetic data, a real Groq round-trip, DB-down degradation, and pool recovery.
- The new scheduler is deployed. `/end`, `/next`, and schedule recovery passed on the Lenovo; actual waking-hours delivery and live session-summary creation/reuse remain to be verified.
- Analytics dashboard (Streamlit) is **not** implemented yet. Postgres now accumulates history from day one.
- No tests, no lint/typecheck config in the repo yet.

## Architecture / key files

| File | Role |
| --- | --- |
| `app/bot.py` | Telegram entrypoint (`python -m app.bot`). Sets up handlers, conversation manager and scheduler; restores the pending job in `post_init`. |
| `app/conversation.py` | `ConversationManager`: `process_message()` (reviewer → converser → store), `generate_topic(chat_id)`, `remember_proactive_message()`, `clear_history()`. Per-chat history (last 20 messages), latest correction, and last five timestamped proactive questions. |
| `app/scheduler.py` | `ProactiveScheduler`: plan, cancel, restore and send one proactive job; waking-hours arithmetic and `chat_id.txt` registration. |
| `app/llm_client.py` | `LLMClient` ABC + `GroqClient`/`OpenAIClient` + `get_llm_client()` factory. |
| `app/memory_store.py` | `MemoryStore`: ChromaDB collection + embedding; `add_exchange`, `search_similar`, `get_recent_exchanges`, `count`. |
| `app/db.py` | `AnalyticsStore`: Postgres pool; sessions, exchanges + errors + `llm_calls`, proactive delivery/reply linking, scoped topic context. |
| `app/schema.sql` | Idempotent schema setup, including `sessions.ended_at`, `proactive_schedule`, and `session_summaries`, applied at `AnalyticsStore` startup. |
| `app/paths.py` | `DATA_DIR` + `data_path()` helper; persistent app files such as `chroma_data/` and `chat_id.txt` resolve through it. |
| `app/prompts.py` | `REVIEWER_SYSTEM` (now includes error `category`), `CONVERSER_SYSTEM`, `TOPIC_GENERATOR` + prompt builders. |
| `app/config.py` | `Settings` (pydantic-settings), reads `.env`, ignores extra keys shared with Compose. |
| `Dockerfile` | Builds the bot image: `python:3.10-slim` + `libgomp1`, installs `requirements.txt` in a cached layer, copies `app/`, runs `python -m app.bot`; sets `FASTEMBED_CACHE_PATH=/data/fastembed_cache`. |
| `.dockerignore` | Keeps secrets, local data, `.venv`, `.git`, and docs out of the image build context. |
| `docker-compose.yml` | `db` and `bot` with persistent data volumes, plus optional `caddy` in the `webhook` profile. Only Caddy publishes a public port; Docker caps bot and Caddy logs. |
| `docker-compose.ngrok.yml` | Optional overlay for the Lenovo's host-installed ngrok agent. Forces webhook mode and publishes the bot's webhook listener to the host only (`127.0.0.1:8443`). |
| `Caddyfile` | Terminates public HTTPS and proxies only `POST /telegram/webhook` to the bot over the Compose network. |
| `run_bot.sh` | Linux launcher (`exec .venv/bin/python -m app.bot`). Fails fast with a clear error if `.venv` is missing. |
| `run_bot.ps1` | Windows launcher (same idea, via `.venv\Scripts\python.exe -m app.bot`). |
| `run_bot.cmd` | Double-clickable trampoline for Windows: calls `run_bot.ps1` with `-ExecutionPolicy Bypass`, pauses on failure so the window doesn't vanish. |
| `.env.example` | Template for config (copy to `.env`). |
| `docs/TIMELINE.md` | Full project history, decisions, phase-by-phase plan, analytics design, consolidated gotchas. Read this after a long break. |
| `docs/PROJECT_GUIDE.md` | Plain-language wiki: how the parts fit, file-by-file reference, and concept explainers (Docker, Compose, Postgres, RAG, vector DBs, async, etc.) plus a Q&A log. Read when confused about a concept. |
| `docs/MIGRATION_LOCAL.md` | Home-server migration runbook: Ubuntu, SSH, Docker, configuration, backups, restore, cutover, and verification. |

## Running locally

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1          # Windows (PowerShell); on Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                # fill in TELEGRAM_TOKEN and LLM_API_KEY
docker compose up -d db             # Postgres for analytics (requires Docker)
python -m app.bot                   # starts in polling mode by default
```

Analytics is optional: if `DATABASE_URL` is unset the bot runs without it. If it is set but Postgres is unreachable **at startup**, the bot fails fast; runtime DB failures only log warnings.

Or skip the terminal: double-click `run_bot.cmd` on Windows, or run `./run_bot.sh` on Linux. Both launchers use `.venv` and fail with a clear error if it doesn't exist yet.

Environment: Windows dev machine + a Linux Mint laptop, **Python 3.10** (so the code's `int | None` / `str | None` syntax is fine, but ≥3.10 is required). Venv folder is standardized to **`.venv`** on all machines (both `venv/` and `.venv` are gitignored). `requirements.txt` is **pinned** (`==` versions, verified working together).

## Config (`config.py` / `.env`)

Key vars (full list in `.env.example` / `config.py`): `TELEGRAM_TOKEN`, `LLM_PROVIDER` (groq/openai), `LLM_MODEL` (default `openai/gpt-oss-20b`), `LLM_API_KEY`, `LLM_BASE_URL`, `GERMAN_LEVEL` (A1-A2), `TIMEZONE` (default `Europe/Berlin`), `DATA_DIR` (default `.`), `DATABASE_URL` (optional; unset = analytics off), `SESSION_GAP_MINUTES` (default 30), `POSTGRES_USER`/`POSTGRES_PASSWORD`/`POSTGRES_DB` (Compose only), `RAG_*`, `EMBEDDING_MODEL`, `SCHEDULE_START_HOUR`/`SCHEDULE_END_HOUR`/`SCHEDULE_MIN/MAX_INTERVAL_MINUTES`, `BOT_MODE` (polling/webhook), `WEBHOOK_URL`/`WEBHOOK_PORT`/`WEBHOOK_SECRET`, `REVIEWER_*`/`CONVERSER_TEMPERATURE`.

## Conventions

- Python 3.10+, with application code in the `app/` package (run via `python -m app.bot` from the project root), stdlib + the deps in `requirements.txt`. Internal imports use `app.*`.
- Keep code comment-light, match existing style.
- Never commit secrets: `.env`, `chroma_data/`, `chat_id.txt`, `bot.log`, `.venv/` are gitignored.
- **Never read or write `.env`** — opencode denies it in `opencode.json`. If a config change is needed, update `.env.example` and tell the owner to apply it to `.env` themselves.
- Preserve provider-agnosticism in any deploy artifacts (Docker, docs) so others can self-host on any VPS/Docker host.
- No test/lint/typecheck setup exists yet — don't invent one without asking the owner first. Run the bot manually to verify behavior (`python -m app.bot`, then talk to it in Telegram).

## Gotchas / watch-outs

- The scheduler's waking-hours check uses `ZoneInfo(settings.timezone)` (default `Europe/Berlin`). When deploying, make sure `TIMEZONE` matches the owner's wall clock — log timestamps themselves are still server-local.
- `SESSION_GAP_MINUTES` controls both proactive idle time and the analytics session gap (default 30). On an older deployment the owner must change an explicit `15` in `.env` and recreate the bot; existing history is retained. The next run is memory-only when analytics is off.
- The bot writes console logs with `httpx` at WARNING. Docker caps the bot and Caddy logs at three 10 MB files each. Legacy `bot.log` and older logs can contain the Telegram token; redact it before sharing excerpts.
- `GroqClient` uses OpenAI's newer **`responses` API** (`input=` / `instructions=` kwargs), not `chat.completions`. Only `OpenAIClient` uses `chat.completions`. Don't "fix" one to look like the other unless intentional.
- `llama-3.1-8b-instant` has already been **retired** by Groq; default is now `openai/gpt-oss-20b`. Groq rotates its catalog — if a model 404s, list models with `client.models.list()` and update `LLM_MODEL`.
- `.env` is shared with Compose, so it contains `POSTGRES_*` keys that are not app settings. `Settings` uses `extra="ignore"`; removing that makes startup fail with `extra_forbidden`.
- Local dev with `DATABASE_URL` set requires `docker compose up -d db`. Analytics is a **deliberate double-write**: Postgres for exact/analytics, Chroma for similarity.
- On the Mint laptop, Docker needs a fresh login after `usermod -aG docker`; in the current shell use `sg docker -c "docker ..."`.
- `AnalyticsStore` uses binary psycopg wheels + a bounded `ConnectionPool`; DB outages at runtime only log warnings, and the pool reconnects when Postgres returns.
- In-memory conversation history is lost on restart (kept per-process only); ChromaDB persists exchanges across restarts, but RAG is enabled by default while a chat is empty.
- The embedding model is English-focused (`bge-small-en`) but the content is largely German — quality limitation, acceptable for now.
- Webhook mode needs a public HTTPS endpoint. The Lenovo uses ngrok with the loopback-only overlay; pass both Compose files when recreating the bot. The ngrok service's pinned `--url` must match `WEBHOOK_URL`; recreate the bot if that value changes. For direct hosting on a reachable network, the optional Caddy service publishes TCP 443.
- Proactive messages use a single `chat_id.txt` (personal-scale feature, one chat at a time).
- Chroma exchanges are shared personal-scale memory (no `chat_id` metadata/filter). Reply history and retained reviews are per chat; this does not make the vector store multi-user-isolated. The topic prompt reads up to five recent sent questions and their reply status from Postgres, with in-memory context as fallback. They are not standalone Chroma entries. The 48h proactive window does not change ordinary semantic retrieval of older exchanges.
- Windows dev shell is PowerShell (`run_bot.cmd` double-click); `run_bot.sh` is for the Linux Mint laptop.

## Documentation maintenance rules — IMPORTANT

1. **Update this `AGENTS.md` file every time a major feature is added or an important bug is fixed.** Keep status, architecture, config, and gotchas accurate. Don't wait for the owner to ask.
2. **Update `README.md` whenever a MAJOR feature or change is implemented** so the user-facing story stays current. (Minor fixes don't require a README change.)
3. **Keep `docs/TIMELINE.md` current** — update its status snapshot and roadmap as phases advance. It is the durable project memory across sessions/workstations.
4. **Maintain `docs/PROJECT_GUIDE.md`** — the plain-language explainer/wiki. If the owner asks a new conceptual question, record it in the guide's Questions & Answers log and make sure the answer is documented. Whenever a new feature, tool, or technology is added to the project, add an explanation (what it is, what tools it uses, how it works) to the guide. Keep it detailed enough to serve as the owner's personal project wiki.
5. **Update `docs/MIGRATION_LOCAL.md` in the same change whenever development affects migration.** Keep prerequisites, configuration, Compose services and volumes, backup/restore commands, cutover, and verification steps consistent with the code. VPS migration would have a separate `MIGRATION_VPS.md` guide if pursued.

## Roadmap (incremental) — full detail in `docs/TIMELINE.md`

1. **Verify locally & tidy** — DONE: scheduler firing and proactive phone delivery verified; `get_recent_exchanges()` ordering fixed; `main.py` deleted; `run_bot.sh` fixed + `run_bot.ps1`/`.cmd` added; `requirements.txt` pinned.
2. **Analytics capture (Phase 2A)** — DONE: `schema.sql`, `db.py` `AnalyticsStore`, reviewer `category`, per-call token usage, `DATA_DIR`, `db` compose service, verified.
3. **Dockerize bot (Phase 2B)** — DONE: stack builds/runs, and bot data survives recreation.
4. **Home-server deployment (Phase 3)** — DONE: configuration and data migrated, with polling and reboot recovery verified. Recurring off-host backups are deferred.
5. **Home-server webhook + HTTPS (Phase 4)** — DONE: ngrok starts on boot with a pinned address, and Telegram replies and schedule recovery were verified. Caddy remains available for networks that accept inbound HTTPS. Portfolio hosting is separate.
6. **Streamlit dashboard (Phase 5)** — read-only Postgres views: activity/streak, session length, topic spread, errors by severity/category, nudge effectiveness.
7. **Polish (Phase 6)** — optional Docker healthcheck, `/stop` quiet mode, Chroma → pgvector consolidation, or VPS hosting as an alternative.
