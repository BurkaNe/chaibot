from aiogram.filters import BaseFilter
from aiogram.types import Message, CallbackQuery
from services.roles import role_registry


class IsAdminFilter(BaseFilter):
    """Пропускает администраторов и владельца."""

    async def __call__(self, event: Message | CallbackQuery) -> bool:
        user = getattr(event, "from_user", None)
        return bool(user and role_registry.is_admin(user.id))


class IsOwnerFilter(BaseFilter):
    """Пропускает только владельца бота (OWNER_ID)."""

    async def __call__(self, event: Message | CallbackQuery) -> bool:
        user = getattr(event, "from_user", None)
        return bool(user and role_registry.is_owner(user.id))
