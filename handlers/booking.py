import html
from aiogram import Router, F, Bot
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery, BufferedInputFile
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from config import get_now, MAX_SEATS_PER_BOOKING, THEATER_NAME
from database import async_session_maker
from handlers.shows import fetch_upcoming_shows_with_booked, get_show_booked_seats
from keyboards import (
    BTN_BOOK,
    BTN_MY_BOOKINGS,
    BTN_CANCEL_BOOKING,
    main_menu_kb,
    shows_list_kb,
    seats_choice_kb,
    guest_name_kb,
    booking_confirm_kb,
    ticket_actions_kb,
    my_bookings_kb,
    cancel_confirm_kb,
)
from models import Show, Booking
from services.phrases import (
    plural_seats,
    random_no_shows,
    random_sold_out,
    random_booking_success,
    random_cancel_success,
)
from services.qr_service import generate_booking_code, build_ticket_qr_png
from services.rich_formatter import format_show_dt

router = Router()


class BookingFSM(StatesGroup):
    entering_name = State()
    confirming = State()


async def _send_ticket_qr(bot: Bot, chat_id: int, booking: Booking, show: Show, intro: str = "") -> None:
    me = await bot.get_me()
    payload = f"https://t.me/{me.username}?start=verify_{booking.code}"
    qr_bytes = build_ticket_qr_png(
        payload=payload,
        code_label=booking.code,
        subtitle=f"{show.show_datetime.strftime('%d.%m %H:%M')} • {plural_seats(booking.seats_count)}",
    )

    caption_parts = []
    if intro:
        caption_parts.append(intro)
    caption_parts.append(
        f"🎫 <b>Электронный билет — театр «{html.escape(THEATER_NAME)}»</b>\n\n"
        f"🎭 <b>Спектакль:</b> {html.escape(show.title)}\n"
        f"📅 <b>Когда:</b> {html.escape(format_show_dt(show))}\n"
        f"📍 <b>Место:</b> {html.escape(show.venue)}\n"
        f"👤 <b>Имя:</b> {html.escape(booking.guest_name)}\n"
        f"💺 <b>Мест:</b> {plural_seats(booking.seats_count)}\n"
        f"🔑 <b>Код брони:</b> <code>{booking.code}</code>\n\n"
        f"<i>Покажите этот QR-код на входе организаторам.</i>"
    )

    await bot.send_photo(
        chat_id=chat_id,
        photo=BufferedInputFile(qr_bytes, filename=f"ticket_{booking.code}.png"),
        caption="\n\n".join(caption_parts),
        reply_markup=ticket_actions_kb(booking.id, show.id),
    )


@router.message(Command("book"), F.chat.type == ChatType.PRIVATE)
@router.message(F.text == BTN_BOOK, F.chat.type == ChatType.PRIVATE)
async def cmd_book_start(message: Message, state: FSMContext):
    await state.clear()
    shows_data = await fetch_upcoming_shows_with_booked(only_active=True)
    if not shows_data:
        await message.answer(random_no_shows())
        return

    await message.answer(
        "🎭 <b>Запись на спектакль</b>\n\n"
        "Выберите удобный показ — в скобках указано, сколько свободных мест осталось:",
        reply_markup=shows_list_kb(shows_data, mode="book"),
    )


@router.callback_query(F.data == "book_back_shows")
async def cb_book_back_shows(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    shows_data = await fetch_upcoming_shows_with_booked(only_active=True)
    if not shows_data:
        await callback.message.edit_text(random_no_shows())
        await callback.answer()
        return

    await callback.message.edit_text(
        "🎭 <b>Запись на спектакль</b>\n\n"
        "Выберите удобный показ:",
        reply_markup=shows_list_kb(shows_data, mode="book"),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("book_show:"))
async def cb_book_pick_show(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        show_id = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        await callback.answer("Показ не найден.", show_alert=True)
        return

    async with async_session_maker() as session:
        show = await session.get(Show, show_id)

    if not show or show.is_archived or not show.is_active:
        await callback.answer("Запись на этот показ сейчас закрыта.", show_alert=True)
        return

    booked = await get_show_booked_seats(show.id)
    free_seats = max(0, show.max_seats - booked)
    if free_seats <= 0:
        await callback.answer("Свободных мест уже нет 😔", show_alert=True)
        await callback.message.answer(random_sold_out())
        return

    text = (
        f"🎭 <b>{html.escape(show.title)}</b>\n"
        f"📅 {html.escape(format_show_dt(show))} • 📍 {html.escape(show.venue)}\n"
        f"💺 Свободно: <b>{plural_seats(free_seats)}</b> из {show.max_seats}\n\n"
        f"<b>Шаг 1 из 2:</b> Сколько мест вы хотите занять? <i>(можно для себя и друзей, до {min(MAX_SEATS_PER_BOOKING, free_seats)})</i>"
    )
    try:
        await callback.message.edit_text(text, reply_markup=seats_choice_kb(show.id, free_seats))
    except Exception:
        await callback.message.answer(text, reply_markup=seats_choice_kb(show.id, free_seats))
    await callback.answer()


@router.callback_query(F.data.startswith("book_seats:"))
async def cb_book_pick_seats(callback: CallbackQuery, state: FSMContext):
    try:
        _, sid_str, count_str = callback.data.split(":")
        show_id = int(sid_str)
        seats_count = int(count_str)
    except (ValueError, IndexError):
        await callback.answer("Некорректные данные.", show_alert=True)
        return

    if seats_count < 1 or seats_count > MAX_SEATS_PER_BOOKING:
        await callback.answer("Недопустимое количество мест.", show_alert=True)
        return

    await state.update_data(show_id=show_id, seats_count=seats_count)
    await state.set_state(BookingFSM.entering_name)

    default_name = callback.from_user.full_name or callback.from_user.first_name or "Зритель"
    await callback.message.edit_text(
        f"💺 Выбрано: <b>{plural_seats(seats_count)}</b>\n\n"
        f"<b>Шаг 2 из 2:</b> На какое имя оформить бронь?\n"
        f"<i>Напишите имя и фамилию в чат или нажмите кнопку ниже:</i>",
        reply_markup=guest_name_kb(default_name),
    )
    await callback.answer()


async def _show_booking_summary(target: Message, state: FSMContext, guest_name: str, edit: bool = False) -> None:
    data = await state.get_data()
    show_id = data.get("show_id")
    seats_count = data.get("seats_count", 1)

    async with async_session_maker() as session:
        show = await session.get(Show, show_id)

    if not show or not show.is_active:
        await state.clear()
        await target.answer("К сожалению, запись на этот показ уже закрыта.")
        return

    await state.update_data(guest_name=guest_name)
    await state.set_state(BookingFSM.confirming)

    summary = (
        f"📋 <b>Проверьте данные брони:</b>\n\n"
        f"🎭 <b>Спектакль:</b> {html.escape(show.title)}\n"
        f"📅 <b>Когда:</b> {html.escape(format_show_dt(show))}\n"
        f"📍 <b>Место:</b> {html.escape(show.venue)}\n"
        f"👤 <b>Имя:</b> {html.escape(guest_name)}\n"
        f"💺 <b>Количество мест:</b> {plural_seats(seats_count)}\n\n"
        f"Нажмите «✅ Подтвердить бронь», чтобы получить QR-билет:"
    )
    if edit:
        await target.edit_text(summary, reply_markup=booking_confirm_kb())
    else:
        await target.answer(summary, reply_markup=booking_confirm_kb())


@router.callback_query(BookingFSM.entering_name, F.data == "book_use_tg_name")
async def cb_book_use_tg_name(callback: CallbackQuery, state: FSMContext):
    default_name = callback.from_user.full_name or callback.from_user.first_name or "Зритель"
    await _show_booking_summary(callback.message, state, default_name, edit=True)
    await callback.answer()


@router.message(BookingFSM.entering_name, F.text)
async def msg_book_enter_name(message: Message, state: FSMContext):
    guest_name = message.text.strip()
    if len(guest_name) < 2 or len(guest_name) > 120:
        await message.answer("⚠️ Пожалуйста, введите корректное имя (от 2 до 120 символов).")
        return
    await _show_booking_summary(message, state, guest_name, edit=False)


@router.callback_query(BookingFSM.confirming, F.data == "book_confirm")
async def cb_book_confirm(callback: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    show_id = data.get("show_id")
    seats_count = int(data.get("seats_count", 1))
    guest_name = data.get("guest_name", callback.from_user.full_name or "Зритель")
    await state.clear()

    # Атомарная проверка лимита мест через SELECT FOR UPDATE
    async with async_session_maker() as session:
        res = await session.execute(
            select(Show).where(Show.id == show_id).with_for_update()
        )
        show = res.scalar_one_or_none()
        if not show or show.is_archived or not show.is_active:
            await callback.message.edit_text("🔒 Запись на этот показ уже закрыта.")
            await callback.answer()
            return

        booked_now = await session.scalar(
            select(func.coalesce(func.sum(Booking.seats_count), 0)).where(
                Booking.show_id == show.id,
                Booking.status.in_(["active", "checked_in"]),
            )
        )
        free_seats = max(0, show.max_seats - int(booked_now or 0))
        if seats_count > free_seats:
            await callback.message.edit_text(
                f"😔 Увы, пока вы оформляли бронь, свободных мест осталось меньше ({plural_seats(free_seats)}).\n"
                f"Попробуйте выбрать меньшее количество мест или другой показ."
            )
            await callback.answer("Недостаточно мест", show_alert=True)
            return

        # Генерируем уникальный код
        code = generate_booking_code()
        for _ in range(5):
            exists = await session.scalar(select(Booking.id).where(Booking.code == code))
            if not exists:
                break
            code = generate_booking_code()

        booking = Booking(
            code=code,
            show_id=show.id,
            user_id=callback.from_user.id,
            guest_name=guest_name,
            seats_count=seats_count,
            status="active",
            created_at=get_now(),
        )
        session.add(booking)
        await session.commit()
        await session.refresh(booking)

    await callback.answer("Бронь подтверждена! 🎉")
    try:
        await callback.message.delete()
    except Exception:
        pass

    await _send_ticket_qr(
        bot=bot,
        chat_id=callback.message.chat.id,
        booking=booking,
        show=show,
        intro=random_booking_success(),
    )


async def _fetch_user_active_bookings(user_id: int) -> list[Booking]:
    async with async_session_maker() as session:
        res = await session.execute(
            select(Booking)
            .join(Show, Booking.show_id == Show.id)
            .options(selectinload(Booking.show))
            .where(
                Booking.user_id == user_id,
                Booking.status == "active",
                Show.is_archived == False,  # noqa: E712
            )
            .order_by(Show.show_datetime.asc())
        )
        return list(res.scalars().all())


@router.message(Command("my"), F.chat.type == ChatType.PRIVATE)
@router.message(F.text == BTN_MY_BOOKINGS, F.chat.type == ChatType.PRIVATE)
async def cmd_my_bookings(message: Message, state: FSMContext):
    await state.clear()
    bookings = await _fetch_user_active_bookings(message.from_user.id)
    if not bookings:
        await message.answer(
            "🎫 У вас пока нет активных броней.\n"
            "Нажмите «🎭 Записаться на спектакль», чтобы выбрать удобный показ!",
            reply_markup=main_menu_kb(message.from_user.id),
        )
        return

    lines = ["🎫 <b>Ваши активные брони:</b>\n"]
    for b in bookings:
        lines.append(
            f"• <b>{html.escape(b.show.title)}</b>\n"
            f"  📅 {html.escape(format_show_dt(b.show))} • 💺 {plural_seats(b.seats_count)} • <code>{b.code}</code>"
        )
    lines.append("\nНажмите на бронь ниже, чтобы открыть QR-билет или отменить запись:")
    await message.answer("\n".join(lines), reply_markup=my_bookings_kb(bookings, cancel_mode=False))


@router.message(F.text == BTN_CANCEL_BOOKING, F.chat.type == ChatType.PRIVATE)
async def cmd_cancel_booking_menu(message: Message, state: FSMContext):
    await state.clear()
    bookings = await _fetch_user_active_bookings(message.from_user.id)
    if not bookings:
        await message.answer(
            "🍃 Активных броней для отмены не найдено.",
            reply_markup=main_menu_kb(message.from_user.id),
        )
        return

    await message.answer(
        "❌ <b>Отмена брони</b>\n\nВыберите бронь, которую хотите отменить:",
        reply_markup=my_bookings_kb(bookings, cancel_mode=True),
    )


@router.callback_query(F.data.startswith("show_qr:"))
async def cb_show_qr(callback: CallbackQuery, bot: Bot):
    try:
        booking_id = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        await callback.answer("Бронь не найдена.", show_alert=True)
        return

    async with async_session_maker() as session:
        res = await session.execute(
            select(Booking)
            .options(selectinload(Booking.show))
            .where(Booking.id == booking_id, Booking.user_id == callback.from_user.id)
        )
        booking = res.scalar_one_or_none()

    if not booking or booking.status != "active":
        await callback.answer("Эта бронь уже не активна.", show_alert=True)
        return

    await callback.answer("Готовлю QR-билет...")
    await _send_ticket_qr(bot, callback.message.chat.id, booking, booking.show)


@router.callback_query(F.data.startswith("cancel_ask:"))
async def cb_cancel_ask(callback: CallbackQuery):
    try:
        booking_id = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        await callback.answer("Бронь не найдена.", show_alert=True)
        return

    async with async_session_maker() as session:
        res = await session.execute(
            select(Booking)
            .options(selectinload(Booking.show))
            .where(Booking.id == booking_id, Booking.user_id == callback.from_user.id)
        )
        booking = res.scalar_one_or_none()

    if not booking or booking.status != "active":
        await callback.answer("Эта бронь уже отменена или использована.", show_alert=True)
        return

    text = (
        f"⚠️ <b>Подтвердите отмену брони</b>\n\n"
        f"🎭 {html.escape(booking.show.title)}\n"
        f"📅 {html.escape(format_show_dt(booking.show))}\n"
        f"💺 {plural_seats(booking.seats_count)} • код <code>{booking.code}</code>\n\n"
        f"Вы уверены, что хотите отменить эту бронь?"
    )
    await callback.message.answer(text, reply_markup=cancel_confirm_kb(booking.id))
    await callback.answer()


@router.callback_query(F.data.startswith("cancel_yes:"))
async def cb_cancel_yes(callback: CallbackQuery):
    try:
        booking_id = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        await callback.answer("Бронь не найдена.", show_alert=True)
        return

    async with async_session_maker() as session:
        booking = await session.get(Booking, booking_id)
        if not booking or booking.user_id != callback.from_user.id:
            await callback.answer("Бронь не найдена.", show_alert=True)
            return
        if booking.status != "active":
            await callback.message.edit_text("Эта бронь уже была отменена ранее.")
            await callback.answer()
            return

        booking.status = "cancelled"
        booking.cancelled_at = get_now()
        await session.commit()

    await callback.message.edit_text(random_cancel_success())
    await callback.answer("Бронь отменена")


@router.callback_query(F.data == "cancel_no")
async def cb_cancel_no(callback: CallbackQuery):
    await callback.message.edit_text("👍 Хорошо, бронь остаётся в силе! До встречи на спектакле 🎭")
    await callback.answer()
