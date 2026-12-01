from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from config import DATABASE_URL, DB_SSL
from models import Base  # noqa: F401

connect_args: dict = {
    "server_settings": {
        "application_name": "chai_theatre_bot",
        "statement_timeout": "60000",
        "idle_in_transaction_session_timeout": "300000",
    },
    # Совместимость с Supabase Transaction Pooler (PgBouncer)
    "statement_cache_size": 0,
}

if DB_SSL:
    connect_args["ssl"] = "require"

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    connect_args=connect_args,
    pool_size=5,
    max_overflow=10,
    pool_timeout=15,
    pool_pre_ping=True,
    pool_recycle=300,
)

async_session_maker = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)
