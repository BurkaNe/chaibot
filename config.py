import os
import logging
from logging.handlers import RotatingFileHandler
from zoneinfo import ZoneInfo
from datetime import datetime
from dotenv import load_dotenv
from sqlalchemy.engine import URL

load_dotenv()

# Telegram
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()

raw_owner = os.getenv("OWNER_ID", "").strip()
OWNER_ID: int = int(raw_owner) if raw_owner.isdigit() else 0

raw_admin_ids = os.getenv("ADMIN_IDS", "")
INITIAL_ADMIN_IDS: list[int] = [
    int(x.strip()) for x in raw_admin_ids.split(",") if x.strip().isdigit()
]

# Настройки театра и бронирования
THEATER_NAME: str = os.getenv("THEATER_NAME", "Зелёный чай").strip() or "Зелёный чай"
SUPPORT_CONTACT: str = os.getenv("SUPPORT_CONTACT", "@sukisuki_0").strip() or "@sukisuki_0"
DEFAULT_SEATS_LIMIT: int = max(1, int(os.getenv("DEFAULT_SEATS_LIMIT", "60") or 60))
MAX_SEATS_PER_BOOKING: int = max(1, int(os.getenv("MAX_SEATS_PER_BOOKING", "5") or 5))

# Время и часовой пояс
TIMEZONE_NAME: str = os.getenv("TIMEZONE", "Europe/Minsk").strip() or "Europe/Minsk"
APP_TZ = ZoneInfo(TIMEZONE_NAME)


def get_now() -> datetime:
    """Текущее локальное время (naive datetime в часовом поясе APP_TZ)."""
    return datetime.now(APP_TZ).replace(tzinfo=None)


# База данных (Supabase / PostgreSQL)
RAW_DATABASE_URL: str = os.getenv("DATABASE_URL", "").strip()
DB_USER: str = os.getenv("DB_USER", "postgres")
DB_PASS: str = os.getenv("DB_PASSWORD", "")
DB_HOST: str = os.getenv("DB_HOST", "localhost")
DB_PORT: int = int(os.getenv("DB_PORT", "5432") or 5432)
DB_NAME: str = os.getenv("DB_NAME", "postgres")
DB_SSL: bool = os.getenv("DB_SSL", "true").strip().lower() not in ("0", "false", "no")


def build_database_url() -> str | URL:
    if RAW_DATABASE_URL:
        url = RAW_DATABASE_URL
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif url.startswith("postgresql://") and "+asyncpg" not in url:
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url
    return URL.create(
        drivername="postgresql+asyncpg",
        username=DB_USER,
        password=DB_PASS,
        host=DB_HOST,
        port=DB_PORT,
        database=DB_NAME,
    )


DATABASE_URL = build_database_url()

# Вебхук и HTTP-сервер (Render)
USE_WEBHOOK: bool = os.getenv("USE_WEBHOOK", "true").strip().lower() not in ("0", "false", "no")
WEBHOOK_PATH: str = "/webhook"
BASE_WEBHOOK_URL: str = os.getenv("BASE_WEBHOOK_URL", "https://chaibot.onrender.com").rstrip("/")
WEBHOOK_SECRET: str | None = os.getenv("WEBHOOK_SECRET", "").strip() or None
WEB_SERVER_HOST: str = "0.0.0.0"
WEB_SERVER_PORT: int = int(os.getenv("PORT", "7860") or 7860)

# Логирование
LOG_FORMAT = "%(asctime)s - [%(levelname)s] - %(name)s - %(message)s"
logger = logging.getLogger("ChaiBot")
logger.setLevel(logging.INFO)

if not logger.handlers:
    file_handler = RotatingFileHandler(
        "bot.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
