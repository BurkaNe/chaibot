from datetime import timedelta
from aiogram import Router, F, Bot
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from sqlalchemy import select, func

from config import get_now
from database import async_session_maker
from keyboards import BTN_INFO, shows_list_kb, show_card_kb
from models import Show, Booking
from services.phrases import random_no_shows
from services.rich_formatter import (
    build_show_rich_message,
    build_schedule_overview_rich_message,
    send_rich_safe,
)

router = Router()


async def fetch_upcoming_shows_with_booked(
    only_active: bool = False,
) -> list[tuple[Show, int]]:
    """Возвращает ближайшие неархивные показы вместе с количеством занятых мест."""
    cutoff = get_now() - timedelta(hours=2)
    async with async_session_maker() as session:
        stmt = (
            select(Show)
            .where(
                Show.is_archived == False,  # noqa: E712
                Show.show_datetime >= cutoff,
            )
            .order_by(Show.show_datetime.asc())
        )
        if only_active:
            stmt = stmt.where(Show.is_active == True)  # noqa: E712

        shows = list((await session.execute(stmt)).scalars().all())
        if not shows:
            return []

        show_ids = [s.id for s in shows]
        booked_res = await session.execute(
            select(Booking.show_id, func.coalesce(func.sum(Booking.seats_count), 0))
            .where(
                Booking.show_id.in_(show_ids),
                Booking.status.in_(["active", "checked_in"]),
            )
            .group_by(Booking.show_id)
        )
        booked_map = {sid: int(cnt or 0) for sid, cnt in booked_res.all()}
        return [(s, booked_map.get(s.id, 0)) for s in shows]


async def get_show_booked_seats(show_id: int) -> int:
    async with async_session_maker() as session:
        val = await session.scalar(
            select(func.coalesce(func.sum(Booking.seats_count), 0)).where(
                Booking.show_id == show_id,
                Booking.status.in_(["active", "checked_in"]),
            )
        )
        return int(val or 0)


async def _send_shows_overview(bot: Bot, chat_id: int) -> None:
    shows_data = await fetch_upcoming_shows_with_booked(only_active=False)
    if not shows_data:
        await bot.send_message(chat_id=chat_id, text=random_no_shows())
        return

    rich_msg, fallback_html = build_schedule_overview_rich_message(shows_data)
    kb = shows_list_kb(shows_data, mode="info")
    await send_rich_safe(
        bot=bot,
        chat_id=chat_id,
        rich_message=rich_msg,
        fallback_html=fallback_html,
        reply_markup=kb,
    )


@router.message(Command("shows"), F.chat.type == ChatType.PRIVATE)
@router.message(F.text == BTN_INFO, F.chat.type == ChatType.PRIVATE)
async def cmd_shows_info(message: Message, state: FSMContext, bot: Bot):
    await state.clear()
    await _send_shows_overview(bot, message.chat.id)


@router.callback_query(F.data == "open_shows_list")
async def cb_open_shows_list(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await state.clear()
    await callback.answer()
    await _send_shows_overview(bot, callback.message.chat.id)


@router.callback_query(F.data.startswith("show_info:"))
async def cb_show_detail(callback: CallbackQuery, bot: Bot):
    try:
        show_id = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        await callback.answer("Показ не найден.", show_alert=True)
        return

    async with async_session_maker() as session:
        show = await session.get(Show, show_id)

    if not show or show.is_archived:
        await callback.answer("Этот показ больше недоступен.", show_alert=True)
        return

    booked = await get_show_booked_seats(show.id)
    free_seats = max(0, show.max_seats - booked)
    rich_msg, fallback_html = build_show_rich_message(show, booked)

    await callback.answer()
    await send_rich_safe(
        bot=bot,
        chat_id=callback.message.chat.id,
        rich_message=rich_msg,
        fallback_html=fallback_html,
        photo_file_id=show.photo_file_id,
        reply_markup=show_card_kb(show, free_seats),
    )
