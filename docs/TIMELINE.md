# Language_Buddy — Project Timeline & Plan

Last updated: 2026-12-27
Branch: `main` · Phase 2A in `9c66608` · Docker/reviewer fixes in `0c4138b` · contextual proactive updates in `a635de2`

This file is the **self-contained project memory**. If you are returning after
months, read this first, then `AGENTS.md` (fast architecture reference) and
`README.md` (user-facing story). It records what the project is, what is done,
what is next, why decisions were made, and what will bite you.

---

## 1. What this project is

A Telegram bot that helps the owner practice German (A1–A2):

1. **Converses** — you write German, the bot replies like a friendly language
   partner. A separate "reviewer" LLM call analyses your message for errors and
   the converser folds corrections into its reply.
2. **Proactively messages** — on a random schedule inside waking hours
   (default 9:00–22:00 Europe/Berlin), it sends a German topic to keep practice
   habitual.
3. **Remembers** — past exchanges are embedded and stored (RAG) so replies can
   reuse context and topics don't repeat.

Built for the Gemma4 hackathon. Secondary purpose: learn LLMs, RAG, and backend
deployment. **The owner wants it built incrementally — do not build the whole
roadmap in one go.**

New planned direction: **analytics on learning progress** (chat logs, time
spent, topic spread, mistakes, nudge effectiveness) via a dashboard.

---

## 2. Where we are right now (snapshot)

- **Phase 0, Phase 1 and Phase 2A are complete.** The bot runs locally in
  polling mode, the scheduler fires, RAG works, and every exchange is captured
  in Postgres.
- **Phase 2B is complete:** Docker build/startup, real conversations, proactive
  delivery, live error capture, and bot-data persistence across recreation were verified.
  Follow-up explanation grounding is rebuilt and running; a live model check
  passed, with fresh phone verification pending. Occasional Markdown remains.
- **Contextual proactive messages:** openers now use bounded Postgres sessions
  for the registered chat. Local SQL and prompt checks passed; the updated
  topic picker still needs a live Lenovo check.
- **Phase 3 is complete:** the Lenovo first ran the migrated bot in polling mode.
  The owner confirmed normal replies and reboot recovery. The
  [local migration runbook](MIGRATION_LOCAL.md) records setup through cutover.
- **Conversation-based scheduling is deployed.** `/end`, `/next`, and pending
  schedule recovery passed on the Lenovo. A live proactive delivery and
  session-summary check remain.
- **Phase 4 is complete:** the Lenovo runs Telegram webhooks through ngrok.
  The pinned hostname, live replies, and reboot recovery were verified.
- **Dashboard has NOT started.** Capture is live, so history accumulates now.
- **Fresh phone/reviewer capture checks remain** — see §9 "Outstanding verification".

---

## 3. Completed work

### Phase 0 — Initial build (earlier sessions)

| Area | Detail |
| --- | --- |
| Bot core (`bot.py`) | `/start` (saves chat_id, clears history), `/bye`, free-text handler |
| Pipeline (`conversation.py`) | reviewer → converser → store; in-memory history (last 20 msgs/chat) |
| LLM clients (`llm_client.py`) | `GroqClient` (default) + `OpenAIClient` behind `LLMClient` ABC |
| RAG (`memory_store.py`) | ChromaDB persistent `./chroma_data/`, FastEmbed `BAAI/bge-small-en-v1.5`, cosine top-k |
| Prompts (`prompts.py`) | reviewer JSON contract, converser persona, topic generator |
| Config (`config.py`) | pydantic-settings from `.env` |
| Scheduler (`scheduler.py`) | `job_queue` random 60–240 min proactive messages, waking-hours gate, self-reschedule |

### Phase 1 — Local verify + tidy (commit `aff2e2f`)

- **Fixed `get_recent_exchanges()` ordering** (`memory_store.py`): was
  `collection.get(limit=N)` then sort → wrong subset. Now fetch all → sort by
  timestamp desc → slice. Correct; acceptable at single-user scale.
- **Added timezone support** (`config.py`, `scheduler.py`): `TIMEZONE` setting
  default `Europe/Berlin`; `ZoneInfo`-based `is_waking_hours()` helper;
  `tzdata` added to requirements (Windows has no system tz database).
- **Deleted `main.py`** — unused FastAPI scaffold.
- **Launchers standardized on `.venv`**:
  - `run_bot.sh` — strict mode, clear error if `.venv` missing, `exec`.
  - `run_bot.ps1` — Windows launcher via `.venv\Scripts\python.exe`.
  - `run_bot.cmd` — double-click trampoline (`-ExecutionPolicy Bypass`, pauses on error).
  - Both machines (Windows + Linux Mint) use `.venv`.
- **`requirements.txt` cleaned + pinned**: removed `fastapi`/`uvicorn`; added
  `tzdata`; pinned `python-dotenv==1.2.4`, `python-telegram-bot[job-queue]==22.8`,
  `openai==3.31.0`, `chromadb==1.5.9`, `fastembed==0.9.0`,
  `pydantic-settings==2.15.0`, `tzdata==2026.5`.
- **Rebuilt local `.venv`** (Python 3.10.0 on Windows) and removed stale `venv/`.
- **Verified**: all modules compile; timezone boundaries (9:00 in / 22:00 out);
  ordering against a real Chroma collection; clean boot twice; scheduler job
  fires at +5s and correctly takes the "no chat_id" path; polling `getUpdates`
  returns 200.
- **Docs**: `AGENTS.md` and `README.md` written/updated.

### Phase 2A — Analytics capture

- **`docker-compose.yml`** — `db` service only: `postgres:16-alpine`, named
  `postgres_data` volume, `127.0.0.1:5432`, `pg_isready` healthcheck, creds from
  `POSTGRES_*` in `.env`.
- **`schema.sql`** — idempotent tables `sessions`, `exchanges`, `errors`,
  `llm_calls`, `proactive_messages` + indexes, applied at startup. `BIGINT
  GENERATED ALWAYS AS IDENTITY`, `TIMESTAMPTZ` in UTC.
- **`db.py`** — `AnalyticsStore` on psycopg v3 with a `ConnectionPool`
  (min 1 / max 4). Sync internals run under `asyncio.to_thread`; public methods
  are `async`. Methods: `start_or_touch_session`, `record_exchange` (exchange +
  errors + llm calls in one transaction), `record_llm_call`, `record_proactive`,
  `mark_proactive_replied`, `close`.
- **Nudge linking** — a proactive row is linked only if it is the latest
  unreplied nudge sent before the reply and **no exchange exists after its
  `sent_at`**. Ignored nudges stay `replied_at NULL` instead of being
  mis-credited by a later message.
- **`paths.py` + `DATA_DIR`** — `chroma_data/`, `chat_id.txt`, `bot.log` all
  resolve through `DATA_DIR` (default `.`), so Phase 2B can mount one volume.
- **Reviewer prompt** — added per-error `category` enum (`articles`,
  `verb_conjugation`, `case`, `word_order`, `preposition`, `vocabulary`,
  `spelling`, `other`). `errors[]` is now parsed and persisted (previously
  discarded).
- **Token usage** — `LLMResponse` carries optional `model` + `LLMUsage`
  (`input_tokens`/`output_tokens`), normalized for Groq Responses and OpenAI
  Chat Completions. One `llm_calls` row per reviewer/converser/topic call.
- **Model fix** — Groq retired `llama-3.1-8b-instant`; default is now
  `openai/gpt-oss-20b` (verified against the Responses API).
- **Config** — `DATABASE_URL` (optional; unset disables analytics),
  `SESSION_GAP_MINUTES`, `DATA_DIR`; `Settings(extra="ignore")` because `.env`
  is shared with Compose (`POSTGRES_*`).
- **Verified** — schema idempotency, session gap, ignored-nudge guard, aggregate
  queries, real Groq round-trip (article error captured with category), DB-down
  reply path, pool recovery, startup fail-fast.

### Repo reorganization

- Application code moved into the `app/` package; run via `python -m app.bot`.
  Internal imports are now `app.*`.
- `schema.sql` moved alongside `app/db.py` (still resolved via `Path(__file__)`).
- `TIMELINE.md` moved to `docs/`; `AGENTS.md`/`README.md` stay at the root.
- Removed the scratch `dummy.py`.
- Launchers (`run_bot.*`) and docs updated to `python -m app.bot`. `.env` and
  `DATA_DIR` stay cwd-relative, so no data file paths changed.

---

## 4. Decisions log (and why)

| Decision | Choice | Why |
| --- | --- | --- |
| Deploy target | Lenovo home server + Ubuntu + Docker | Reuse existing hardware; VPS remains optional |
| Telegram mode | Polling for the initial migration; webhooks for the live Lenovo deployment | Verify the data move first, then switch to incoming Telegram updates |
| Public HTTPS | ngrok with a pinned address on the Lenovo; Caddy as a direct-hosting option | Inbound TCP 443 timed out on the current network |
| Timezone | `Europe/Berlin` | Owner's wall clock; set `TZ` in container |
| `main.py` | Deleted | Unused scaffold; no FastAPI needed — PTB serves its own webhook |
| Venv folder | `.venv` everywhere | Python default, editor auto-detect, matches Mint laptop |
| Analytics DB | **Postgres** (in docker-compose) | Learning goal; one service added during Dockerize; opens pgvector path |
| Analytics timing | **Capture now, dashboard after deploy** | Start accumulating history; keep deployment as focus |
| Dashboard tech | **Streamlit** | Pure Python, fastest, least frontend work |
| Data split | Postgres = source of truth/analytics; Chroma = vector index | Each tool for its strength; deliberate double-write |

### Why a relational DB for analytics (and not Chroma)

Chroma is a vector store: great at similarity, bad at `GROUP BY`, joins,
aggregations, ordered queries. Recency and analytics belong in SQL. This is the
standard split: **SQL for exact/chronological, vector DB for semantic**, RAG is
the pattern that feeds vector results into the LLM.

### SQLite vs Postgres (the reasoning, kept for later)

- SQLite is objectively sufficient for one user and zero infra; works with the
  double-click launcher.
- Postgres costs one compose service, needs Docker running for local dev, but
  teaches real ops (roles, backups, migrations) and enables `pgvector` later —
  which could replace ChromaDB (and its heavy deps) entirely.
- **Chosen Postgres deliberately, as a learning investment, introduced during
  Dockerization** so it is set up once.

### "Why fetch all" gotcha explained

Chroma `get(limit=N)` has no ordering guarantee, so any correct "most recent"
logic must sort client-side. At ~20 exchanges/day it takes years to reach
100k rows and the fetch is local/file-backed — milliseconds. Do not prematurely
optimize; if it ever slows, scope by `chat_id`, then add a time window, then
split recency into SQL.

---

## 5. Current architecture

| File | Role |
| --- | --- |
| `app/bot.py` | Entrypoint; handlers, builds manager/store, restores scheduler in `post_init`, polling/webhook |
| `app/conversation.py` | `process_message` (reviewer→converser→store), `generate_topic`, `clear_history` |
| `app/scheduler.py` | `chat_id.txt` persistence, `send_proactive_message`, `is_waking_hours`, `schedule_next` |
| `app/llm_client.py` | `LLMResponse` + `GroqClient`/`OpenAIClient` + `get_llm_client()` |
| `app/memory_store.py` | Chroma collection, embeddings, similarity, recent, count |
| `app/db.py` | `AnalyticsStore`: sessions, exchanges, errors, `llm_calls`, proactive rows |
| `app/schema.sql` | Idempotent schema applied at analytics startup |
| `app/paths.py` | `DATA_DIR` + `data_path()` |
| `docker-compose.yml` | `db` and `bot` services with named volumes |
| `app/prompts.py` | Reviewer/converser/topic prompts + builders |
| `app/config.py` | `Settings` (ignores Compose-only `POSTGRES_*`) |
| `run_bot.{sh,ps1,cmd}` | Launchers (`.venv`, `python -m app.bot`) |
| `AGENTS.md` / `README.md` | Agent guide / user guide |

Reviewer `errors[]` used to be discarded; `conversation.py` now parses and
persists every error with category/severity plus per-call model/token usage.

---

## 6. Roadmap (canonical)

### Phase 1 — Local verify + tidy ✅ DONE (`aff2e2f`)

### Phase 2A — Postgres + capture ✅ DONE (`9c66608`)

What shipped (details in §3): `db` compose service, `schema.sql`, `db.py`
(`AnalyticsStore` on psycopg v3 + pool), reviewer `category`, `llm_calls` token
usage, live capture in `conversation.py`, proactive logging in `scheduler.py`,
`DATA_DIR` refactor, and non-blocking/degrading error handling. Verified with
synthetic data, a real Groq round-trip, and DB-down tests.

### Phase 2B — Dockerize bot ✅ DONE (`0c4138b`)

- `Dockerfile` — `python:3.10-slim` + `libgomp1` for onnxruntime,
  `requirements.txt` installed in a cached layer, `COPY app`, `CMD python -m
  app.bot`; `FASTEMBED_CACHE_PATH=/data/fastembed_cache`.
- `.dockerignore` — excludes `.venv`, `venv`, `__pycache__`, `.git`,
  `chroma_data`, logs, `.env`, `chat_id.txt`, `data/`, docs.
- Compose `bot` service — `build: .`, `depends_on: db (healthy)`,
  `env_file: .env`, overrides `DATABASE_URL`→`db`, `DATA_DIR=/data`,
  `TZ=Europe/Berlin`; `bot_data` volume holds chroma/chat_id/log/embedding cache.
- VERIFIED: stack builds/boots in polling mode; owner received real replies,
  corrections and a proactive topic. After rebuild/recreation, two Chroma entries
  remained, the saved chat was reused, and embedding startup reused the cache.
- Fixed Telegram formatting: plain-text, short-paragraph/numbered-list prompt,
  no tables or Markdown markers. Telegram replies are sent as plain text.
- Fixed reviewer parsing: raw/fenced JSON and JSON surrounded by prose accepted;
  empty/malformed output warns. Normalized parsed reviews reach the converser
  regardless of JSON whitespace (including errors with a false `has_errors` flag).
- Reviewer scope is now explicitly the newest message, including repeated mistakes.
- VERIFIED with throwaway mocked checks: parsing, forwarding, analytics error
  capture, and invalid-output warnings. No synthetic rows written to real stores.
- VERIFIED: owner confirmed improved reply layout. Exchange #3 saved a minor
  `case` error (`meinem Freunden` → `meinen Freunden`); its English follow-up (#4)
  correctly had no new learner errors. The model still sometimes emits Markdown.
- First two exchanges had zero error rows because reviewer output was empty or
  fenced JSON. Old records are not backfilled. Empty output still means no usable
  review: a warning makes this visible, but does not recover missing errors.
- Follow-up explanation bug: saved reviewer explanation was correct, but the
  converser invented a confused extra claim about `Freunden` when asked in English.
  Added `_latest_reviews` per chat (source sentence + parsed errors/explanations),
  passed as historical reference when there are no current errors. Prompt asks
  for actual changes only, using the existing explanation, not extra corrections.
  Clean/invalid reviews preserve the reference; new corrections replace it.
  `/start`, `/bye`, or restart clear it; historical errors are not counted again.
- VERIFIED: mocked retention/replacement/isolation/reset/analytics checks and
  one live English explanation (correct `meinem` → `meinen` explanation; still
  used bold markers). Rebuilt bot polls successfully with all four Chroma entries.
- Separate application follow-up: phone verification of the grounded explanation
  after rebuild is still open and can be checked during home-server verification.
- Contextual proactive messaging (2026-12-08, `a635de2`): direct live Chroma searches ranked
  the illness exchange #1 for three health queries (distances 0.3149, 0.3374,
  0.5164). Storage/retrieval worked; the old proactive generator used topic labels
  only and never received the illness text.
- The original `generate_topic(chat_id)` included text/timestamps from the newest 10
  exchanges only within 48h, current local time, and up to five sent proactive
  questions within 48h. Message text capped at 1500 characters per user/bot turn.
  Rejects invalid, naive, and future timestamps. Prompt prefers unresolved
  personal follow-ups, respects newer updates, and avoids repeated questions.
- Successful Telegram sends enter per-chat assistant history (last 20 messages)
  and timestamped sent-question state. Failed sends do not. Proactive rows remain
  in Postgres, not standalone Chroma entries; in-memory sent-question state clears
  on `/start`, `/bye`, or restart and is not restored from SQL. Chroma remains a
  shared single-owner collection without chat-ID filtering.
- Added reply retrieval logs (IDs/distances) and proactive context counts. No
  changes to embedding model, schema, or ordinary reply retrieval's time range.
- VERIFIED: mocked age-boundary/stale/future/invalid filtering, local time,
  history/reset/bounds, reply context, analytics and send success/failure checks.
  Live illness context generated a check-in; a recovery update generated a fresh
  topic. An initial stale-context check exposed illness-example prompt bias;
  separating the empty-context fresh-topic path fixed it. Final live samples:
  illness → "Wie geht es dir jetzt? Fühlst du dich schon besser?"; already asked
  with no reply → breakfast question; month-old illness → weekend question.
  Diagnostic samples sent no Telegram messages and wrote no synthetic exchanges.
- Recreated bot polls successfully. First contextual production proactive send
  returned Telegram 200 and saved Postgres row #4; four exchanges and one error
  remain, confirming diagnostics did not add synthetic learning history.

### Phase 3 — Deploy on the home server ✅ DONE

**2026-12-25 status:** The owner chose a second-hand Lenovo V520s
(type 10NM, i3-7100, 8 GB RAM, wired Ethernet) and reused a working 256 GB
SanDisk SATA SSD. Ubuntu Server 24.04 LTS was installed from a balenaEtcher USB,
replacing Windows 10. The guided LVM layout was expanded from 100 GiB for `/`
to roughly 235 GiB, keeping separate `/boot` and `/boot/efi`. OpenSSH works from
the Windows dev PC; the server was updated, rebooted, and reached over SSH again.
Docker Engine and Compose were installed from Docker's official APT repository.
Docker startup was enabled; `hello-world` and `docker compose version` passed.

**2026-12-26 cutover:** The owner cloned from GitHub over SSH, configured the
Ubuntu copy for polling, and migrated a logical Postgres dump plus an archive
of `chroma_data/` and `chat_id.txt` over SCP. Both were restored before the
first start, with the Windows poller stopped. The first message retrieved five
Chroma matches but failed at the reviewer with Groq `401 Invalid API Key`.
Replacing the key and recreating the bot container fixed it. Normal replies
and reboot recovery were confirmed.

See [MIGRATION_LOCAL](MIGRATION_LOCAL.md) for all commands and
[Project Guide §9](PROJECT_GUIDE.md#9-how-docker-is-used-to-deploy) for background.
Proactive delivery during the Lenovo's waking window still needs verification.
Recurring off-host backups are deferred, low priority, and not required for
webhook deployment. Revisit them if retaining production data becomes important.

**2026-12-27 scheduler update:** Replaced the five-second startup attempt and
30-minute off-hours checks with one conversation-based check-in. The shared
idle/session gap defaults to 30 minutes. Random waits carry over into the next
waking window; text replaces the plan, `/end` skips the idle period, and
`/next` exposes the time. Postgres saves the pending time separately from
sent-question history, and recent reply status can inform the next prompt.
Confirmed locally with controlled-time scheduler checks and a disposable
Postgres upgrade from the older session schema. The later webhook cutover
verified `/end`, `/next`, and schedule recovery on the Lenovo; live delivery
during the waking window still needs checking.

**Proactive topic context:** Moved chronological recall from Chroma to
chat-scoped Postgres sessions. Uses a 48-hour window, up to three sessions
and 24 exchanges, and a 6,000-character transcript budget with excerpt
markers. Latest distinct topic labels replace the old slice that could pick
older labels. Verified with disposable Postgres and a mocked LLM call,
including newer recovery context, historical rows without sessions, and a
neutral fallback. No schema or timing changes in that update.

**Lazy session summaries:** a due check-in can generate and cache one
structured summary for the latest eligible closed practice session. The
source must fit within the 48-hour window; validation errors, write errors,
and preparation timeouts use the raw transcript fallback. Added
`session_summaries` to startup SQL. Local disposable-Postgres and mocked
model checks passed for closure, age eligibility, cache reuse, source updates,
input bounds, and fallback. Live Lenovo verification remains pending.

### Phase 4 — Public HTTPS + Telegram webhooks on the home server ✅ DONE

The router's public WAN IPv4 matched the external IPv4, and DuckDNS resolved
correctly. Caddy worked on the LAN, but Let's Encrypt and a phone on mobile
data could not connect to TCP 443 even after the forward was configured.
An ngrok dummy-page tunnel succeeded from mobile data. The optional
`docker-compose.ngrok.yml` overlay binds the bot only to the Lenovo's
loopback address (`127.0.0.1:8443`) so the host-installed agent can reach it.

**2026-12-28 cutover:** Real Telegram replies worked in webhook mode. The
move from foreground ngrok to `language-buddy-ngrok.service` initially opened
a different URL, leaving Telegram pointing at the old one. Pinning the
assigned HTTPS address with `--url` and recreating the bot with the matching
`WEBHOOK_URL` restored replies. After a Lenovo reboot, the owner confirmed
that ngrok came back at the same address, the containers started, `/next`
showed the restored plan, and a new Telegram message received a reply.

The Compose `webhook` profile adds Caddy, which proxies only
`POST /telegram/webhook` to the bot's private port. The bot installs the PTB
`webhooks` extra and checks a separate `WEBHOOK_SECRET`. The bot now logs
only to the console, with `httpx` at WARNING; Docker limits bot and Caddy
logs to three 10 MB files each. See the [migration runbook](MIGRATION_LOCAL.md#switching-the-lenovo-to-webhooks-with-ngrok)
for the live cutover and Telegram verification.

### Phase 5 — Streamlit dashboard

Separate container, read-only DB connection. Views: activity/streak,
session length, topic spread, error rate by severity/category over time,
proactive nudge effectiveness (sent vs replied, time-to-reply).

### Phase 6 — Polish / future ideas

Deploy docs, optional Docker healthcheck, practice streaks, `/stop` quiet mode,
potential Chroma → pgvector consolidation.

### Optional future alternative: VPS hosting

The same Compose stack can move to a VPS later if the owner wants it. The
following pricing examples are from earlier research, not a current comparison.

| Option | Cost | Notes |
| --- | --- | --- |
| Oracle Cloud Free Tier | $0 | Fiddly signup; instances sometimes reclaimed |
| Hetzner CX23 (2 vCPU/4 GB) | ~€6/mo | EU, good value, Berlin-friendly |
| DigitalOcean Basic (1 GB) | ~$6/mo | Friendliest docs |
| Contabo (4 vCPU/8 GB) | ~$6.25/mo | More RAM, less polished |

Domains: **Cloudflare Registrar** sells at cost (~$10/yr `.com`); budget TLDs
(`.xyz`, `.top`, `.online`) ~$1–3 first year. Realistic floor ~€5–8/mo, or
~€5/yr with Oracle free tier.

---

## 7. Analytics design (capture implemented, UI pending)

**Capture layer is the real work (~80%); the UI is ~20%.**

- Reviewer output (`errors[]`) is now persisted with category/severity;
  per-call model/token/latency usage lives in `llm_calls`.
- **"Time spent" is inferred, not measured**: Telegram gives no session events.
  Use a gap heuristic (silence ≥ `SESSION_GAP_MINUTES` or `/end` starts a new
  session on the next ordinary message) and
  report session count/length, active days, streak — not literal wall-clock.
- **Mistake categories** require a reviewer prompt change, not a DB feature.
- **Nudge effectiveness**: log each proactive message and mark it replied when
  the next user message arrives; measures whether the bot's prompting works.
- Postgres for analytics/logs, Chroma stays for similarity. Same content stored
  twice on purpose (different jobs).

---

## 8. Gotchas / watch-outs (consolidated)

**Environment**
- Python **3.10+** required (`int | None` syntax). Windows venv = 3.10.0.
- Both machines use **`.venv`**; `.gitignore` already covers `venv/` and `.venv`.
- `requirements.txt` is **pinned** — keep it that way.
- Windows `zoneinfo` needs **`tzdata`** or `ZoneInfo("Europe/Berlin")` throws.

**Runtime**
- `GroqClient` uses OpenAI's newer **`responses` API** (`input=`/`instructions=`),
  NOT `chat.completions`; `OpenAIClient` uses `chat.completions`. Do not
  accidentally "unify" them.
- `llama-3.1-8b-instant` was **retired** by Groq. Default is now
  `openai/gpt-oss-20b`; if a model 404s, list models and update `LLM_MODEL`.
- In-memory history dies on restart (by design); Chroma persists.
- Embedding model is **English-focused** (`bge-small-en`) for German content —
  known quality limitation.
- `chat_id.txt` supports a **single chat only** (personal-scale by design).

**Analytics / Postgres**
- With `DATABASE_URL` set, local dev requires `docker compose up -d db`.
  Unset it to run the bot without analytics.
- **FastEmbed downloads ~80 MB on first run** — in Docker, use a cache volume
  or bake it in, else every rebuild re-downloads.
- **onnxruntime needs `libgomp1`** on slim images; Chroma pulls heavy deps
  (image likely 1 GB+).
- No Alembic yet. The scheduler upgrade uses additive, idempotent startup
  SQL for `sessions.ended_at` and `proactive_schedule`.
- Reviewer output may omit `category` (older prompt/model) — code defaults to
  `other` and tolerates malformed error entries.
- Token usage is normalized: Groq Responses (`input/output_tokens`) vs OpenAI
  Chat Completions (`prompt/completion_tokens`). Missing usage = NULL columns.
- `.env` is shared with Compose; `Settings(extra="ignore")` is required or
  startup fails on `POSTGRES_*`.
- On Mint, Docker needs a fresh login after `usermod -aG docker`; use
  `sg docker -c "docker ..."` until then.

**Security / logs**
- Old `bot.log` files and Docker logs can contain full Telegram URLs with the
  bot token. Redact before sharing. The current bot logs to the console and
  suppresses routine `httpx` request logs.
- Never commit `.env`, `chroma_data/`, `chat_id.txt`, `bot.log`, `.venv/`.

**Verification**
- There is **no test/lint/typecheck setup**. Per `AGENTS.md`, do not invent one
  without asking the owner. Verify by running the bot manually and with
  throwaway scripts.

---

## 9. Outstanding verification (do this first when you return)

- [x] Real phone conversation and corrections work with the Docker stack.
- [x] Owner received a proactive topic; latest rebuild also returned Telegram
      `sendMessage` 200.
- [x] Exchanges and LLM calls saved; Chroma history survives bot recreation.
- [x] Improved layout confirmed by owner; live reviewer error saved for exchange #3.
- [ ] Fresh phone test: resend incorrect German, then request an English explanation
      and confirm it describes only the actual correction. Retained review starts
      empty after rebuild, so asking about the old sentence alone is insufficient
      to verify this new reference path.
- [ ] Occasional bold/italic Markdown markers remain despite the prompt instruction.
- [x] Restore both data stores on Ubuntu and verify the phone-to-bot loop and
      automatic startup after reboot.
- [x] Deploy the scheduler update and verify `/end`, `/next`, and the restored
      pending time after reboot on the Lenovo.
- [x] Verify public HTTPS and Telegram webhook replies through ngrok, including
      after reboot.
- [ ] Observe a live waking-hours check-in on the Lenovo and verify proactive
      context and session-summary creation/reuse on eligible check-ins.
- [ ] If anything misbehaves, check `docker compose logs --tail=100 bot` and reply quality.

---

## 10. How to resume

```powershell
# Windows
docker compose up -d db        # analytics DB (optional if DATABASE_URL unset)
.\.venv\Scripts\Activate.ps1   # or just double-click run_bot.cmd
python -m app.bot
```

```bash
# Linux Mint
docker compose up -d db        # analytics DB (optional if DATABASE_URL unset)
source .venv/bin/activate
python -m app.bot
```

The Lenovo is the active webhook deployment. Keep the Windows poller stopped.
For another home-host move, use [MIGRATION_LOCAL](MIGRATION_LOCAL.md). See §9
for the remaining live application checks.

**Defaults already chosen** (unless the owner changes them): psycopg v3 sync +
`asyncio.to_thread`; no ORM; no Alembic yet; do the `DATA_DIR` refactor now;
keep `chat_id.txt` for now (remove later); Streamlit for the dashboard.

---

## 11. Documentation rules (from `AGENTS.md`)

1. Update **`AGENTS.md`** on every major feature or important bug fix.
2. Update **`README.md`** on every MAJOR feature/change.
3. Keep **this file** current too: update the snapshot (§2), completed work
   (§3), and status of the roadmap (§6) whenever a phase advances.
