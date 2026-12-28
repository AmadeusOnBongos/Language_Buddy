# Language_Buddy

A Telegram bot that helps you practice German (A1–A2) by chatting with you like a friendly language partner — and by reaching out to you first when you least expect it, so practice becomes a habit.

Built as an entry for the Gemma4 hackathon and as a hands-on project for learning LLMs, RAG, and backend deployment.

## What it currently does

- **Chats with you in German.** Write a message in German and the bot replies naturally, keeping the conversation going with questions.
- **Quietly corrects you.** Behind the scenes, a "reviewer" checks each of your messages for grammar and word-choice errors. The bot then works corrections into its reply — directly for major errors, more lightly for minor ones.
- **Messages you first, with context.** On a random schedule during waking hours (default 9:00–22:00), the bot can follow up on a recent conversation — for example, asking how you feel after mentioning illness — or choose a fresh German topic. It considers timestamped exchanges from the past 48 hours and remembers sent questions during the current run.
- **Remembers the past.** It keeps a memory of previous conversations and uses them to pull up relevant context and avoid repeating old topics.
- **Records your progress.** Every exchange, correction and LLM call is stored in Postgres (topics, error categories, tokens, sessions, and whether proactive nudges get answered) so a future stats dashboard can show your learning history.

## Current status

- Everything above works locally (Windows/any Python 3.10+ machine).
- **Progress tracking is live** — analytics capture runs against a local Postgres container.
- **Dockerization is complete** — bot + Postgres, persistent memory, conversations and proactive delivery were verified locally.
- **Home deployment:** the Lenovo runs the bot in webhook mode through ngrok. Telegram replies and schedule recovery were verified after a reboot, with the tunnel starting automatically on the same HTTPS address. See [the migration guide](docs/MIGRATION_LOCAL.md#switching-the-lenovo-to-webhooks-with-ngrok).

## Getting started (run it yourself)

**Requirements:** Python 3.10+, a Telegram bot token, an LLM API key, and Docker (for the optional analytics database).

1. Create a bot with [@BotFather](https://t.me/BotFather) on Telegram and paste the token into your project's `.env`.
2. Get an API key (default provider is [Groq](https://console.groq.com/); OpenAI is also supported via `LLM_PROVIDER`).
3. Install dependencies and start:

   ```bash
   python -m venv .venv
   .venv\Scripts\Activate.ps1          # Windows (PowerShell); on Linux: source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env                # fill in TELEGRAM_TOKEN and LLM_API_KEY
   docker compose up -d db             # analytics database
   python -m app.bot
   ```

   Or skip the terminal: double-click `run_bot.cmd` on Windows, or run `./run_bot.sh` on Linux. Both launchers use `.venv` and fail with a clear error if it doesn't exist yet.

   Prefer no database? Remove/leave empty `DATABASE_URL` in `.env` and the bot runs without analytics.

4. Open your bot in Telegram, send `/start`, and just start typing in German. The bot will occasionally message you on its own, too.

All configuration (LLM model, difficulty level, schedule times/intervals, bot mode) lives in `.env` — see `.env.example`.

To run the whole stack in Docker instead of a local Python process:

```bash
docker compose up -d --build
```

Every message/reply pair is saved immediately after reply generation; it does not
wait for the conversation to end. Chroma provides semantic recall for replies;
proactive messages use up to three recent sessions for the current chat from
Postgres, with a 48-hour cutoff. A successfully sent question enters chat history so
the bot can understand your answer. This short-term sent-question history resets
on `/start`, `/bye`, or restart; Postgres still supplies recent sent questions
and reply status.

When a check-in is due, the bot can summarize the latest eligible closed
session and cache it in Postgres. Later check-ins reuse that summary alongside
recent turns. It doesn't generate a summary after every message or at the moment
the session ends.

The bot plans its next check-in after 30 minutes of quiet plus a random wait
that only counts during waking hours. Sending a new message replaces the plan;
`/end` ends the conversation immediately and starts the random wait. `/next`
shows the planned local time. Postgres keeps the pending time across restarts.

## How corrections work

- **Major errors** (meaning changes or the sentence becomes unintelligible) → corrected immediately and gently.
- **Minor errors** (articles, endings, etc.) → corrected lightly when appropriate, so the conversation doesn't turn into a grammar class.

## Roadmap

- [x] **Local polish** — scheduler firing verified in polling mode, bug fixes, pinned dependencies
- [x] **Progress tracking** — Postgres capture of sessions, exchanges, corrections, tokens and nudges
- [x] **Dockerize** — container + Compose setup with persistent storage
- [x] **Deploy to the home server** — configuration and data migrated; polling and reboot recovery verified
- [x] **Enable Telegram webhooks** — ngrok tunnel, live replies, and reboot recovery verified on the Lenovo
- [ ] **Optional: VPS hosting** — the same Compose stack can move to a rented server later
- [ ] **Future ideas** — practice streaks, a `/stop` quiet mode, and a small stats site

## For developers

Everything a developer/agent needs (architecture, conventions, gotchas, roadmap) is in [`AGENTS.md`](AGENTS.md).

For a plain-language explainer of how the pieces fit together and the concepts behind them (Docker, Postgres, RAG, vector databases, LLMs, async, and more), see the project wiki: [`docs/PROJECT_GUIDE.md`](docs/PROJECT_GUIDE.md).

To move an existing installation to another home server, follow [`docs/MIGRATION_LOCAL.md`](docs/MIGRATION_LOCAL.md).
