from aiogram import Router, F
from aiogram.enums import ChatType
from aiogram.types import Message, CallbackQuery

from keyboards import main_menu_kb
from services.phrases import (
    random_unexpected_text,
    random_unexpected_media,
    random_stale_callback,
    random_coming_soon,
)

router = Router()


@router.callback_query(F.data.startswith("coming_soon:"))
async def cb_coming_soon(callback: CallbackQuery):
    feature = callback.data.split(":", maxsplit=1)[1] or "Новый раздел"
    await callback.answer(random_coming_soon(feature), show_alert=True)


@router.callback_query()
async def cb_unknown_fallback(callback: CallbackQuery):
    await callback.answer(random_stale_callback(), show_alert=True)


@router.message(F.chat.type == ChatType.PRIVATE, F.text)
async def msg_unexpected_text(message: Message):
    await message.answer(
        random_unexpected_text(),
        reply_markup=main_menu_kb(message.from_user.id),
    )


@router.message(F.chat.type == ChatType.PRIVATE)
async def msg_unexpected_media(message: Message):
    await message.answer(
        random_unexpected_media(),
        reply_markup=main_menu_kb(message.from_user.id),
    )
