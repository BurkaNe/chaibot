import asyncio
from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

from config import (
    BOT_TOKEN,
    USE_WEBHOOK,
    WEBHOOK_PATH,
    BASE_WEBHOOK_URL,
    WEBHOOK_SECRET,
    WEB_SERVER_HOST,
    WEB_SERVER_PORT,
    THEATER_NAME,
    logger,
)
from database import async_session_maker, engine
from models import Base
from middlewares.metrics_middleware import MetricsMiddleware
from middlewares.user_tracking import UserTrackingMiddleware
from services.roles import role_registry
from services.reminders import reminders_loop
from handlers import start, shows, booking, admin, owner, fallback

background_tasks: list[asyncio.Task] = []


async def handle_ping(request: web.Request) -> web.Response:
    return web.Response(text=f"ChaiBot ({THEATER_NAME}) is alive! 🎭", status=200)


async def on_startup(bot: Bot, dispatcher: Dispatcher):
    logger.info("🔄 Инициализация ChaiBot...")

    # 1. Автоматическое создание таблиц в Supabase (существующие не затрагиваются)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("✅ Схема базы данных проверена/инициализирована")

    # 2. Загрузка ролей (Owner + Admins) в память
    async with async_session_maker() as session:
        await role_registry.load(session)

    # 3. Команды меню бота
    await bot.set_my_commands([
        BotCommand(command="start", description="Главное меню"),
        BotCommand(command="book", description="Записаться на спектакль"),
        BotCommand(command="shows", description="Афиша и информация о показах"),
        BotCommand(command="my", description="Мои брони и QR-билеты"),
        BotCommand(command="help", description="Помощь и настройки уведомлений"),
    ])

    # 4. Установка Webhook (в режиме Render)
    if USE_WEBHOOK:
        webhook_url = f"{BASE_WEBHOOK_URL}{WEBHOOK_PATH}"
        allowed_updates = dispatcher.resolve_used_update_types()
        logger.info(f"🌐 Установка вебхука: {webhook_url} (updates={allowed_updates})")
        await bot.set_webhook(
            url=webhook_url,
            drop_pending_updates=True,
            secret_token=WEBHOOK_SECRET,
            allowed_updates=allowed_updates,
        )
        logger.info("✅ Вебхук успешно установлен")
    else:
        await bot.delete_webhook(drop_pending_updates=True)
        logger.info("🔁 Режим Long Polling активен (вебхук отключён)")

    # 5. Запуск фонового планировщика напоминаний
    reminder_task = asyncio.create_task(reminders_loop(bot))
    background_tasks.append(reminder_task)


async def on_shutdown(bot: Bot):
    logger.info("🛑 Остановка ChaiBot...")
    for task in background_tasks:
        task.cancel()
    if background_tasks:
        await asyncio.gather(*background_tasks, return_exceptions=True)

    await bot.session.close()
    await engine.dispose()
    logger.info("✅ Все сессии и пулы БД корректно закрыты")


def build_dispatcher() -> Dispatcher:
    dp = Dispatcher()

    # Middlewares
    metrics_mw = MetricsMiddleware()
    user_mw = UserTrackingMiddleware()
    dp.message.middleware(metrics_mw)
    dp.callback_query.middleware(metrics_mw)
    dp.message.middleware(user_mw)
    dp.callback_query.middleware(user_mw)

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    # Порядок роутеров важен: сначала специализированные, в самом конце fallback
    dp.include_router(owner.router)
    dp.include_router(admin.router)
    dp.include_router(start.router)
    dp.include_router(shows.router)
    dp.include_router(booking.router)
    dp.include_router(fallback.router)
    return dp


def main():
    if not BOT_TOKEN:
        logger.critical("❌ BOT_TOKEN не задан в переменных окружения!")
        return

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher()

    if USE_WEBHOOK:
        app = web.Application()
        app.router.add_get("/", handle_ping)
        app.router.add_get("/health", handle_ping)

        webhook_handler = SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            secret_token=WEBHOOK_SECRET,
        )
        webhook_handler.register(app, path=WEBHOOK_PATH)
        setup_application(app, dp, bot=bot)

        logger.info(f"🚀 Запуск веб-сервера на {WEB_SERVER_HOST}:{WEB_SERVER_PORT}...")
        web.run_app(app, host=WEB_SERVER_HOST, port=WEB_SERVER_PORT)
    else:
        logger.info("🚀 Запуск в локальном режиме Long Polling...")
        asyncio.run(dp.start_polling(bot))


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот штатно остановлен")
