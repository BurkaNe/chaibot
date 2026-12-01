from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery, User as TgUser

from config import get_now
from database import async_session_maker
from models import User
from services.roles import role_registry


class UserTrackingMiddleware(BaseMiddleware):
    """
    Тихо сохраняет/обновляет профиль пользователя в БД при первом контакте
    или при смене имени/username (с кэшированием в памяти, чтобы не дёргать БД на каждый клик).
    """

    def __init__(self) -> None:
        self._known_profiles: dict[int, tuple[str | None, str]] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        tg_user: TgUser | None = None
        if isinstance(event, (Message, CallbackQuery)):
            tg_user = event.from_user

        if tg_user and not tg_user.is_bot:
            profile_sig = (tg_user.username, tg_user.full_name)
            if self._known_profiles.get(tg_user.id) != profile_sig:
                await self._upsert_user(tg_user)
                self._known_profiles[tg_user.id] = profile_sig

        return await handler(event, data)

    async def _upsert_user(self, tg_user: TgUser) -> None:
        async with async_session_maker() as session:
            user = await session.get(User, tg_user.id)
            now = get_now()
            if user:
                user.username = tg_user.username
                user.first_name = tg_user.first_name or "Зритель"
                user.full_name = tg_user.full_name or user.first_name
                user.last_seen_at = now
            else:
                user = User(
                    telegram_id=tg_user.id,
                    username=tg_user.username,
                    first_name=tg_user.first_name or "Зритель",
                    full_name=tg_user.full_name or tg_user.first_name or "Зритель",
                    role=role_registry.get_role(tg_user.id),
                    registered_at=now,
                    last_seen_at=now,
                )
                session.add(user)
            await session.commit()
