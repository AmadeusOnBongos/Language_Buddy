import logging
from zoneinfo import ZoneInfo

from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters

from app.config import settings
from app.conversation import ConversationManager
from app.db import AnalyticsStore
from app.llm_client import get_llm_client
from app.memory_store import MemoryStore
from app.scheduler import ProactiveScheduler, load_chat_id, save_chat_id

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

WEBHOOK_PATH = "telegram/webhook"

conversation_manager: ConversationManager | None = None


async def start(update: Update, context):
    chat_id = update.effective_chat.id
    scheduler: ProactiveScheduler = context.bot_data["scheduler"]
    previous_chat_id = load_chat_id()
    if previous_chat_id is not None:
        await scheduler.cancel(previous_chat_id)
    save_chat_id(chat_id)
    if conversation_manager:
        conversation_manager.clear_history(chat_id)
    await update.message.reply_text(
        "Hallo! Ich bin dein Sprachbuddy. 👋\n"
        "Ich helfe dir, Deutsch zu üben. Schreib mir einfach "
        "eine Nachricht auf Deutsch!\n\n"
        "Ich werde dir auch ab und zu eine Nachricht schreiben, "
        "damit du üben kannst."
    )
    await scheduler.plan(context.application, chat_id)


async def bye(update: Update, _context):
    if conversation_manager:
        conversation_manager.clear_history(update.effective_chat.id)
    await update.message.reply_text(
        "Tschüss! Es hat Spaß gemacht, mit dir zu reden. 👋\n"
        "Schreib mir einfach, wenn du wieder üben willst!"
    )


async def end(update: Update, context):
    chat_id = update.effective_chat.id
    scheduler: ProactiveScheduler = context.bot_data["scheduler"]
    await scheduler.cancel(chat_id)
    if scheduler.analytics:
        try:
            await scheduler.analytics.end_session(chat_id)
        except Exception as exc:
            logger.warning("Could not close analytics session: %s", exc)
    await scheduler.plan(context.application, chat_id, already_idle=True)
    await update.message.reply_text("Alles klar, bis später! 👋")


async def next_proactive(update: Update, context):
    scheduler: ProactiveScheduler = context.bot_data["scheduler"]
    when = scheduler.next_time(update.effective_chat.id)
    if when is None:
        await update.message.reply_text("Es ist gerade keine Nachricht geplant.")
    else:
        local = when.astimezone(ZoneInfo(settings.timezone))
        await update.message.reply_text(f"Nächste geplante Nachricht: {local:%d.%m.%Y um %H:%M %Z}")


async def handle_message(update: Update, context):
    if not update.message or not update.message.text:
        return

    chat_id = update.effective_chat.id
    user_message = update.message.text
    scheduler: ProactiveScheduler = context.bot_data["scheduler"]
    await scheduler.cancel(chat_id)

    try:
        bot_reply = await conversation_manager.process_message(chat_id, user_message)
        await update.message.reply_text(bot_reply)
    except Exception as e:
        logger.error(f"Error processing message: {e}", exc_info=True)
        await update.message.reply_text(
            "Entschuldigung, ich habe einen Fehler gemacht. "
            "Kannst du das nochmal sagen?"
        )
    await scheduler.plan(context.application, chat_id)


def main():
    global conversation_manager

    logger.info("Initializing LLM client...")
    llm = get_llm_client()

    analytics = None
    if settings.database_url:
        logger.info("Initializing analytics store...")
        analytics = AnalyticsStore(
            settings.database_url,
            session_gap_minutes=settings.session_gap_minutes,
        )
    else:
        logger.info("DATABASE_URL not set — analytics disabled")

    logger.info("Initializing memory store...")
    memory = MemoryStore()
    logger.info(f"Memory store ready. Existing entries: {memory.count()}")

    conversation_manager = ConversationManager(llm, memory, analytics)

    scheduler = ProactiveScheduler(conversation_manager, analytics)
    app = Application.builder().token(settings.telegram_token).post_init(scheduler.restore).build()
    app.bot_data["scheduler"] = scheduler

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("bye", bye))
    app.add_handler(CommandHandler("end", end))
    app.add_handler(CommandHandler("next", next_proactive))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info(f"Starting bot in {settings.bot_mode} mode...")

    try:
        if settings.bot_mode == "webhook":
            app.run_webhook(
                listen="0.0.0.0",
                port=settings.webhook_port,
                url_path=WEBHOOK_PATH,
                webhook_url=f"{settings.webhook_url.rstrip('/')}/{WEBHOOK_PATH}",
                secret_token=settings.webhook_secret,
                allowed_updates=Update.ALL_TYPES,
            )
        else:
            app.run_polling(allowed_updates=Update.ALL_TYPES)
    finally:
        if analytics:
            analytics.close()


if __name__ == "__main__":
    main()
