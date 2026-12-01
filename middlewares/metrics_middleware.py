from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery
from services.metrics import metrics_service


class MetricsMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user_id = None
        is_callback = False

        if isinstance(event, Message) and event.from_user:
            user_id = event.from_user.id
            is_callback = False
        elif isinstance(event, CallbackQuery) and event.from_user:
            user_id = event.from_user.id
            is_callback = True

        if user_id is not None:
            metrics_service.track(user_id=user_id, is_callback=is_callback)

        return await handler(event, data)
