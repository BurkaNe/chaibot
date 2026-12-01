import asyncio
import html
import os
from datetime import datetime

from aiogram import Router, F, Bot
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery, BufferedInputFile, FSInputFile
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from config import get_now, DEFAULT_SEATS_LIMIT, logger
from database import async_session_maker
from filters.roles import IsAdminFilter
from keyboards import (
    BTN_ADMIN_STATS,
    BTN_ADMIN_PANEL,
    admin_panel_kb,
    admin_stats_kb,
    admin_shows_kb,
    admin_show_detail_kb,
    admin_seat_limit_preset_kb,
    admin_skip_photo_kb,
    admin_delete_show_confirm_kb,
    admin_checkin_kb,
    broadcast_target_kb,
    broadcast_confirm_kb,
    cancel_fsm_kb,
)
from models import User, Show, Booking
from services.exporter import build_show_guests_xlsx
from services.metrics import metrics_service
from services.phrases import plural_seats
from services.reminders import send_manual_show_reminder
from services.rich_formatter import (
    format_show_dt,
    format_show_dt_short,
    build_show_rich_message,
    build_admin_stats_rich_message,
    send_rich_safe,
)
from services.roles import role_registry, ROLE_LABELS

router = Router()
router.message.filter(IsAdminFilter())
router.callback_query.filter(IsAdminFilter())


class CreateShowFSM(StatesGroup):
    title = State()
    datetime_str = State()
    venue = State()
    description = State()
    max_seats = State()
    photo = State()


class EditShowFSM(StatesGroup):
    limit = State()
    desc = State()
    dt_venue = State()
    photo = State()


class VerifyTicketFSM(StatesGroup):
    waiting_code = State()


class BroadcastFSM(StatesGroup):
    waiting_content = State()
    confirming = State()


def _parse_user_datetime(raw: str) -> datetime | None:
    """Поддерживает форматы 'ДД.ММ.ГГГГ ЧЧ:ММ' и 'ДД.ММ ЧЧ:ММ'."""
    text = raw.strip()
    for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%y %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    try:
        parsed = datetime.strptime(text, "%d.%m %H:%M")
        now = get_now()
        candidate = parsed.replace(year=now.year)
        if candidate < now:
            candidate = candidate.replace(year=now.year + 1)
        return candidate
    except ValueError:
        return None


async def _fetch_all_non_archived_shows() -> list[tuple[Show, int]]:
    async with async_session_maker() as session:
        shows = list(
            (
                await session.execute(
                    select(Show)
                    .where(Show.is_archived == False)  # noqa: E712
                    .order_by(Show.show_datetime.asc())
                )
            ).scalars().all()
        )
        if not shows:
            return []
        ids = [s.id for s in shows]
        booked_res = await session.execute(
            select(Booking.show_id, func.coalesce(func.sum(Booking.seats_count), 0))
            .where(Booking.show_id.in_(ids), Booking.status.in_(["active", "checked_in"]))
            .group_by(Booking.show_id)
        )
        bmap = {sid: int(cnt or 0) for sid, cnt in booked_res.all()}
        return [(s, bmap.get(s.id, 0)) for s in shows]


async def _render_show_detail_text(show_id: int) -> tuple[Show | None, str]:
    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            return None, ""
        booked = int(
            await session.scalar(
                select(func.coalesce(func.sum(Booking.seats_count), 0)).where(
                    Booking.show_id == show.id,
                    Booking.status.in_(["active", "checked_in"]),
                )
            )
            or 0
        )
        checked_in = int(
            await session.scalar(
                select(func.coalesce(func.sum(Booking.seats_count), 0)).where(
                    Booking.show_id == show.id,
                    Booking.status == "checked_in",
                )
            )
            or 0
        )

    free = max(0, show.max_seats - booked)
    status_str = "🟢 Запись открыта" if show.is_active else "🔒 Запись закрыта"
    photo_str = "🖼 Прикреплено" if show.photo_file_id else "— Нет фото"
    text = (
        f"🎭 <b>{html.escape(show.title)}</b>\n\n"
        f"📅 <b>Дата:</b> {html.escape(format_show_dt(show))}\n"
        f"📍 <b>Место:</b> {html.escape(show.venue)}\n"
        f"📊 <b>Статус:</b> {status_str}\n"
        f"💺 <b>Места:</b> занято <b>{booked}</b> / {show.max_seats} (свободно <b>{free}</b>) | вход: <b>{checked_in}</b>\n"
        f"🖼 <b>Фото афиши:</b> {photo_str}\n\n"
        f"📝 <b>Описание:</b>\n<i>{html.escape(show.description[:500] or 'Не указано')}</i>"
    )
    return show, text


# ==================== ГЛАВНАЯ АДМИН-ПАНЕЛЬ ====================

@router.message(Command("admin"), F.chat.type == ChatType.PRIVATE)
@router.message(F.text == BTN_ADMIN_PANEL, F.chat.type == ChatType.PRIVATE)
async def cmd_admin_panel(message: Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    role_label = ROLE_LABELS[role_registry.get_role(uid)]
    await message.answer(
        f"⚙️ <b>Панель управления</b>\n"
        f"Ваш уровень доступа: <b>{role_label}</b>\n\n"
        f"Выберите нужный раздел ниже:",
        reply_markup=admin_panel_kb(is_owner=role_registry.is_owner(uid)),
    )


@router.callback_query(F.data == "adm_home")
async def cb_admin_home(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    uid = callback.from_user.id
    role_label = ROLE_LABELS[role_registry.get_role(uid)]
    text = (
        f"⚙️ <b>Панель управления</b>\n"
        f"Ваш уровень доступа: <b>{role_label}</b>\n\n"
        f"Выберите нужный раздел ниже:"
    )
    try:
        await callback.message.edit_text(text, reply_markup=admin_panel_kb(is_owner=role_registry.is_owner(uid)))
    except Exception:
        await callback.message.answer(text, reply_markup=admin_panel_kb(is_owner=role_registry.is_owner(uid)))
    await callback.answer()


# ==================== СТАТИСТИКА (RICH MESSAGE) ====================

async def _send_stats(bot: Bot, chat_id: int) -> None:
    m = metrics_service.get_stats()
    async with async_session_maker() as session:
        total_users = int(await session.scalar(select(func.count(User.telegram_id))) or 0)
        notif_users = int(
            await session.scalar(
                select(func.count(User.telegram_id)).where(User.notifications_enabled == True)  # noqa: E712
            )
            or 0
        )
        total_active_bookings = int(
            await session.scalar(
                select(func.count(Booking.id)).where(Booking.status.in_(["active", "checked_in"]))
            )
            or 0
        )
        total_booked_seats = int(
            await session.scalar(
                select(func.coalesce(func.sum(Booking.seats_count), 0)).where(
                    Booking.status.in_(["active", "checked_in"])
                )
            )
            or 0
        )
        total_checked_in_seats = int(
            await session.scalar(
                select(func.coalesce(func.sum(Booking.seats_count), 0)).where(
                    Booking.status == "checked_in"
                )
            )
            or 0
        )

        shows = list(
            (
                await session.execute(
                    select(Show)
                    .where(Show.is_archived == False)  # noqa: E712
                    .order_by(Show.show_datetime.asc())
                )
            ).scalars().all()
        )

        shows_stats = []
        for s in shows:
            booked = int(
                await session.scalar(
                    select(func.coalesce(func.sum(Booking.seats_count), 0)).where(
                        Booking.show_id == s.id,
                        Booking.status.in_(["active", "checked_in"]),
                    )
                )
                or 0
            )
            checked = int(
                await session.scalar(
                    select(func.coalesce(func.sum(Booking.seats_count), 0)).where(
                        Booking.show_id == s.id,
                        Booking.status == "checked_in",
                    )
                )
                or 0
            )
            shows_stats.append({
                "id": s.id,
                "title": s.title,
                "dt_short": format_show_dt_short(s),
                "booked": booked,
                "max_seats": s.max_seats,
                "free": max(0, s.max_seats - booked),
                "checked_in": checked,
                "is_active": s.is_active,
            })

    rich_msg, fallback_html = build_admin_stats_rich_message(
        metrics=m,
        total_users=total_users,
        notif_users=notif_users,
        total_active_bookings=total_active_bookings,
        total_booked_seats=total_booked_seats,
        total_checked_in_seats=total_checked_in_seats,
        shows_stats=shows_stats,
    )
    await send_rich_safe(
        bot=bot,
        chat_id=chat_id,
        rich_message=rich_msg,
        fallback_html=fallback_html,
        reply_markup=admin_stats_kb(shows),
    )


@router.message(Command("stats"), F.chat.type == ChatType.PRIVATE)
@router.message(F.text == BTN_ADMIN_STATS, F.chat.type == ChatType.PRIVATE)
async def cmd_admin_stats(message: Message, state: FSMContext, bot: Bot):
    await state.clear()
    await _send_stats(bot, message.chat.id)


@router.callback_query(F.data == "adm_stats")
async def cb_admin_stats(callback: CallbackQuery, bot: Bot):
    await callback.answer("Обновляю статистику...")
    await _send_stats(bot, callback.message.chat.id)


# ==================== УПРАВЛЕНИЕ ПОКАЗАМИ ====================

@router.callback_query(F.data == "adm_shows")
async def cb_admin_shows(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    shows_data = await _fetch_all_non_archived_shows()
    text = (
        "🎭 <b>Управление показами</b>\n\n"
        "Создайте новый показ или выберите существующий, чтобы изменить лимит мест, описание, фото или посмотреть список гостей:"
    )
    try:
        await callback.message.edit_text(text, reply_markup=admin_shows_kb(shows_data))
    except Exception:
        await callback.message.answer(text, reply_markup=admin_shows_kb(shows_data))
    await callback.answer()


@router.callback_query(F.data.startswith("adm_show:"))
async def cb_admin_show_detail(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    show_id = int(callback.data.split(":")[1])
    show, text = await _render_show_detail_text(show_id)
    if not show:
        await callback.answer("Показ не найден.", show_alert=True)
        return
    try:
        await callback.message.edit_text(text, reply_markup=admin_show_detail_kb(show))
    except Exception:
        await callback.message.answer(text, reply_markup=admin_show_detail_kb(show))
    await callback.answer()


@router.callback_query(F.data.startswith("adm_preview:"))
async def cb_admin_show_preview(callback: CallbackQuery, bot: Bot):
    show_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await callback.answer("Показ не найден.", show_alert=True)
            return
        booked = int(
            await session.scalar(
                select(func.coalesce(func.sum(Booking.seats_count), 0)).where(
                    Booking.show_id == show.id,
                    Booking.status.in_(["active", "checked_in"]),
                )
            )
            or 0
        )

    rich_msg, fallback_html = build_show_rich_message(show, booked)
    await callback.answer("Предпросмотр Rich Message")
    await send_rich_safe(
        bot=bot,
        chat_id=callback.message.chat.id,
        rich_message=rich_msg,
        fallback_html=fallback_html,
        photo_file_id=show.photo_file_id,
    )


# --- Создание нового показа (FSM) ---

@router.callback_query(F.data == "adm_show_create")
async def cb_create_show_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(CreateShowFSM.title)
    await callback.message.edit_text(
        "➕ <b>Создание нового показа</b>\n\n"
        "<b>Шаг 1 из 6:</b> Введите название спектакля:",
        reply_markup=cancel_fsm_kb(),
    )
    await callback.answer()


@router.message(CreateShowFSM.title, F.text)
async def fsm_create_show_title(message: Message, state: FSMContext):
    title = message.text.strip()
    if len(title) < 2 or len(title) > 180:
        await message.answer("⚠️ Название должно быть от 2 до 180 символов. Попробуйте снова:")
        return
    await state.update_data(title=title)
    await state.set_state(CreateShowFSM.datetime_str)
    await message.answer(
        "<b>Шаг 2 из 6:</b> Введите дату и время показа в формате <code>ДД.ММ.ГГГГ ЧЧ:ММ</code> "
        "(или коротко <code>ДД.ММ ЧЧ:ММ</code>).\n"
        "<i>Например: 18.12.2026 19:00</i>",
        reply_markup=cancel_fsm_kb(),
    )


@router.message(CreateShowFSM.datetime_str, F.text)
async def fsm_create_show_dt(message: Message, state: FSMContext):
    dt = _parse_user_datetime(message.text)
    if not dt:
        await message.answer(
            "⚠️ Не удалось распознать дату.\n"
            "Введите в формате <code>ДД.ММ.ГГГГ ЧЧ:ММ</code> (например: <code>20.12.2026 18:30</code>):",
            reply_markup=cancel_fsm_kb(),
        )
        return
    await state.update_data(show_datetime=dt.isoformat())
    await state.set_state(CreateShowFSM.venue)
    await message.answer(
        "<b>Шаг 3 из 6:</b> Укажите место проведения (зал / адрес):",
        reply_markup=cancel_fsm_kb(),
    )


@router.message(CreateShowFSM.venue, F.text)
async def fsm_create_show_venue(message: Message, state: FSMContext):
    venue = message.text.strip()
    if len(venue) < 2 or len(venue) > 240:
        await message.answer("⚠️ Укажите корректное место (от 2 до 240 символов):")
        return
    await state.update_data(venue=venue)
    await state.set_state(CreateShowFSM.description)
    await message.answer(
        "<b>Шаг 4 из 6:</b> Напишите описание спектакля (о чём он, продолжительность, детали для зрителей).\n"
        "<i>Оно красиво оформится в Rich-карточке показа:</i>",
        reply_markup=cancel_fsm_kb(),
    )


@router.message(CreateShowFSM.description, F.text)
async def fsm_create_show_desc(message: Message, state: FSMContext):
    desc = message.text.strip()
    await state.update_data(description=desc)
    await state.set_state(CreateShowFSM.max_seats)
    await message.answer(
        f"<b>Шаг 5 из 6:</b> Укажите лимит мест на этот показ (по умолчанию <b>{DEFAULT_SEATS_LIMIT}</b>).\n"
        f"Нажмите кнопку ниже или введите своё число:",
        reply_markup=admin_seat_limit_preset_kb(),
    )


@router.callback_query(CreateShowFSM.max_seats, F.data.startswith("adm_limit_val:"))
async def fsm_create_show_limit_btn(callback: CallbackQuery, state: FSMContext):
    limit = int(callback.data.split(":")[1])
    await state.update_data(max_seats=limit)
    await state.set_state(CreateShowFSM.photo)
    await callback.message.edit_text(
        f"💺 Лимит установлен: <b>{limit}</b> мест.\n\n"
        f"<b>Шаг 6 из 6:</b> Пришлите <b>фото афиши</b> (оно встроится прямо в Rich-карточку показа) "
        f"или нажмите «⏭ Пропустить (без фото)»:",
        reply_markup=admin_skip_photo_kb(),
    )
    await callback.answer()


@router.message(CreateShowFSM.max_seats, F.text)
async def fsm_create_show_limit_text(message: Message, state: FSMContext):
    raw = message.text.strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 5000):
        await message.answer("⚠️ Введите целое число от 1 до 5000:")
        return
    limit = int(raw)
    await state.update_data(max_seats=limit)
    await state.set_state(CreateShowFSM.photo)
    await message.answer(
        f"💺 Лимит установлен: <b>{limit}</b> мест.\n\n"
        f"<b>Шаг 6 из 6:</b> Пришлите <b>фото афиши</b> (оно встроится прямо в Rich-карточку показа) "
        f"или нажмите «⏭ Пропустить (без фото)»:",
        reply_markup=admin_skip_photo_kb(),
    )


async def _finalize_create_show(
    target_chat_id: int,
    creator_id: int,
    state: FSMContext,
    bot: Bot,
    photo_file_id: str | None,
) -> None:
    data = await state.get_data()
    await state.clear()

    async with async_session_maker() as session:
        show = Show(
            title=data["title"],
            show_datetime=datetime.fromisoformat(data["show_datetime"]),
            venue=data["venue"],
            description=data.get("description", ""),
            max_seats=int(data.get("max_seats", DEFAULT_SEATS_LIMIT)),
            photo_file_id=photo_file_id,
            is_active=True,
            created_by=creator_id,
            created_at=get_now(),
        )
        session.add(show)
        await session.commit()
        await session.refresh(show)

    _, detail_text = await _render_show_detail_text(show.id)
    await bot.send_message(
        chat_id=target_chat_id,
        text=f"✅ <b>Показ успешно создан!</b>\n\n{detail_text}",
        reply_markup=admin_show_detail_kb(show),
    )


@router.callback_query(CreateShowFSM.photo, F.data == "adm_skip_photo")
async def fsm_create_show_skip_photo(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer("Создаю показ без фото...")
    try:
        await callback.message.delete()
    except Exception:
        pass
    await _finalize_create_show(callback.message.chat.id, callback.from_user.id, state, bot, photo_file_id=None)


@router.message(CreateShowFSM.photo, F.photo)
async def fsm_create_show_photo(message: Message, state: FSMContext, bot: Bot):
    file_id = message.photo[-1].file_id
    await _finalize_create_show(message.chat.id, message.from_user.id, state, bot, photo_file_id=file_id)


@router.message(CreateShowFSM.photo)
async def fsm_create_show_photo_invalid(message: Message):
    await message.answer(
        "🖼 Пришлите именно фотографию (как изображение, не файлом) или нажмите «⏭ Пропустить (без фото)»:",
        reply_markup=admin_skip_photo_kb(),
    )


# --- Редактирование показа ---

@router.callback_query(F.data.startswith("adm_toggle_show:"))
async def cb_toggle_show(callback: CallbackQuery):
    show_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await callback.answer("Показ не найден.", show_alert=True)
            return
        show.is_active = not show.is_active
        await session.commit()

    show, text = await _render_show_detail_text(show_id)
    await callback.message.edit_text(text, reply_markup=admin_show_detail_kb(show))
    await callback.answer("Статус записи обновлён")


@router.callback_query(F.data.startswith("adm_edit_limit:"))
async def cb_edit_limit_start(callback: CallbackQuery, state: FSMContext):
    show_id = int(callback.data.split(":")[1])
    await state.set_state(EditShowFSM.limit)
    await state.update_data(show_id=show_id)
    await callback.message.edit_text(
        "💺 Введите новый лимит мест для этого показа (целое число, например <code>60</code> или <code>80</code>):",
        reply_markup=cancel_fsm_kb(),
    )
    await callback.answer()


@router.message(EditShowFSM.limit, F.text)
async def fsm_edit_limit_save(message: Message, state: FSMContext):
    raw = message.text.strip()
    if not raw.isdigit() or not (1 <= int(raw) <= 5000):
        await message.answer("⚠️ Введите целое число от 1 до 5000:")
        return
    data = await state.get_data()
    show_id = data["show_id"]
    await state.clear()

    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await message.answer("Показ не найден.")
            return
        show.max_seats = int(raw)
        await session.commit()

    show, text = await _render_show_detail_text(show_id)
    await message.answer(f"✅ Лимит мест обновлён!\n\n{text}", reply_markup=admin_show_detail_kb(show))


@router.callback_query(F.data.startswith("adm_edit_desc:"))
async def cb_edit_desc_start(callback: CallbackQuery, state: FSMContext):
    show_id = int(callback.data.split(":")[1])
    await state.set_state(EditShowFSM.desc)
    await state.update_data(show_id=show_id)
    await callback.message.edit_text(
        "✏️ Пришлите новое описание спектакля.\n"
        "<i>Подсказка: если хотите сменить и название, напишите его первой строкой с префиксом <code># </code>, "
        "а со следующей строки — описание.</i>",
        reply_markup=cancel_fsm_kb(),
    )
    await callback.answer()


@router.message(EditShowFSM.desc, F.text)
async def fsm_edit_desc_save(message: Message, state: FSMContext):
    data = await state.get_data()
    show_id = data["show_id"]
    await state.clear()

    lines = message.text.strip().splitlines()
    new_title = None
    if lines and lines[0].startswith("# "):
        new_title = lines[0][2:].strip()
        new_desc = "\n".join(lines[1:]).strip()
    else:
        new_desc = message.text.strip()

    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await message.answer("Показ не найден.")
            return
        if new_title:
            show.title = new_title[:180]
        if new_desc:
            show.description = new_desc
        await session.commit()

    show, text = await _render_show_detail_text(show_id)
    await message.answer(f"✅ Информация о показе обновлена!\n\n{text}", reply_markup=admin_show_detail_kb(show))


@router.callback_query(F.data.startswith("adm_edit_dt:"))
async def cb_edit_dt_start(callback: CallbackQuery, state: FSMContext):
    show_id = int(callback.data.split(":")[1])
    await state.set_state(EditShowFSM.dt_venue)
    await state.update_data(show_id=show_id)
    await callback.message.edit_text(
        "📅 Введите новую дату и время в формате <code>ДД.ММ.ГГГГ ЧЧ:ММ</code>.\n"
        "Если нужно сменить и место проведения — добавьте его через <code>|</code>.\n"
        "<i>Пример: 20.12.2026 19:00 | Актовый зал, 2 этаж</i>",
        reply_markup=cancel_fsm_kb(),
    )
    await callback.answer()


@router.message(EditShowFSM.dt_venue, F.text)
async def fsm_edit_dt_save(message: Message, state: FSMContext):
    parts = [p.strip() for p in message.text.split("|", maxsplit=1)]
    dt = _parse_user_datetime(parts[0])
    if not dt:
        await message.answer("⚠️ Не удалось распознать дату. Формат: <code>ДД.ММ.ГГГГ ЧЧ:ММ</code>")
        return

    data = await state.get_data()
    show_id = data["show_id"]
    await state.clear()

    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await message.answer("Показ не найден.")
            return
        show.show_datetime = dt
        if len(parts) > 1 and parts[1]:
            show.venue = parts[1][:240]
        await session.commit()

    show, text = await _render_show_detail_text(show_id)
    await message.answer(f"✅ Дата/место обновлены!\n\n{text}", reply_markup=admin_show_detail_kb(show))


@router.callback_query(F.data.startswith("adm_edit_photo:"))
async def cb_edit_photo_start(callback: CallbackQuery, state: FSMContext):
    show_id = int(callback.data.split(":")[1])
    await state.set_state(EditShowFSM.photo)
    await state.update_data(show_id=show_id)
    await callback.message.edit_text(
        "🖼 Пришлите новое фото афиши для этого показа:",
        reply_markup=cancel_fsm_kb(),
    )
    await callback.answer()


@router.message(EditShowFSM.photo, F.photo)
async def fsm_edit_photo_save(message: Message, state: FSMContext):
    data = await state.get_data()
    show_id = data["show_id"]
    await state.clear()
    file_id = message.photo[-1].file_id

    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await message.answer("Показ не найден.")
            return
        show.photo_file_id = file_id
        await session.commit()

    show, text = await _render_show_detail_text(show_id)
    await message.answer(f"✅ Фото афиши обновлено!\n\n{text}", reply_markup=admin_show_detail_kb(show))


@router.callback_query(F.data.startswith("adm_del_photo:"))
async def cb_del_photo(callback: CallbackQuery):
    show_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await callback.answer("Показ не найден.", show_alert=True)
            return
        show.photo_file_id = None
        await session.commit()

    show, text = await _render_show_detail_text(show_id)
    await callback.message.edit_text(text, reply_markup=admin_show_detail_kb(show))
    await callback.answer("Фото удалено из карточки показа")


@router.callback_query(F.data.startswith("adm_del_show_ask:"))
async def cb_del_show_ask(callback: CallbackQuery):
    show_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await callback.answer("Показ не найден.", show_alert=True)
            return
        active_cnt = int(
            await session.scalar(
                select(func.count(Booking.id)).where(
                    Booking.show_id == show_id, Booking.status == "active"
                )
            )
            or 0
        )
    warn = f"\n⚠️ <b>Внимание:</b> на этот показ есть активные брони ({active_cnt} шт.)!" if active_cnt else ""
    await callback.message.edit_text(
        f"🗑 Вы уверены, что хотите удалить показ <b>«{html.escape(show.title)}»</b>?{warn}",
        reply_markup=admin_delete_show_confirm_kb(show_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm_del_show_yes:"))
async def cb_del_show_yes(callback: CallbackQuery):
    show_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if show:
            await session.delete(show)
            await session.commit()
    shows_data = await _fetch_all_non_archived_shows()
    await callback.message.edit_text(
        "🗑 Показ удалён.\n\n🎭 <b>Управление показами:</b>",
        reply_markup=admin_shows_kb(shows_data),
    )
    await callback.answer("Удалено")


# --- Списки гостей, Excel, напоминания ---

@router.callback_query(F.data.startswith("adm_guests:"))
async def cb_show_guests(callback: CallbackQuery):
    show_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await callback.answer("Показ не найден.", show_alert=True)
            return
        bookings = list(
            (
                await session.execute(
                    select(Booking)
                    .options(selectinload(Booking.user))
                    .where(Booking.show_id == show_id, Booking.status.in_(["active", "checked_in"]))
                    .order_by(Booking.created_at.asc())
                )
            ).scalars().all()
        )

    if not bookings:
        await callback.answer("На этот показ пока никто не записался.", show_alert=True)
        return

    total_seats = sum(b.seats_count for b in bookings)
    lines = [
        f"📋 <b>Гости показа «{html.escape(show.title)}»</b> ({format_show_dt_short(show)})",
        f"Всего броней: <b>{len(bookings)}</b> | Мест: <b>{total_seats}/{show.max_seats}</b>\n",
    ]
    for idx, b in enumerate(bookings[:60], start=1):
        mark = "✅" if b.status == "checked_in" else "🎫"
        handle = f" (@{b.user.username})" if (b.user and b.user.username) else ""
        lines.append(
            f"{idx}. {mark} <b>{html.escape(b.guest_name)}</b>{html.escape(handle)} — "
            f"{plural_seats(b.seats_count)} • <code>{b.code}</code>"
        )
    if len(bookings) > 60:
        lines.append(f"\n<i>…и ещё {len(bookings) - 60}. Полный список доступен в Excel-выгрузке.</i>")

    await callback.answer()
    await callback.message.answer("\n".join(lines))


@router.callback_query(F.data.startswith("adm_export:"))
async def cb_export_guests(callback: CallbackQuery, bot: Bot):
    show_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await callback.answer("Показ не найден.", show_alert=True)
            return
        bookings = list(
            (
                await session.execute(
                    select(Booking)
                    .options(selectinload(Booking.user))
                    .where(Booking.show_id == show_id)
                    .order_by(Booking.created_at.asc())
                )
            ).scalars().all()
        )

    xlsx_bytes = build_show_guests_xlsx(show, bookings)
    filename = f"guests_show_{show.id}_{show.show_datetime.strftime('%Y%m%d')}.xlsx"
    await callback.answer("Выгружаю Excel...")
    await bot.send_document(
        chat_id=callback.message.chat.id,
        document=BufferedInputFile(xlsx_bytes, filename=filename),
        caption=f"📥 Список гостей: <b>{html.escape(show.title)}</b> ({format_show_dt_short(show)})",
    )


@router.callback_query(F.data.startswith("adm_remind:"))
async def cb_manual_remind(callback: CallbackQuery, bot: Bot):
    show_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        show = await session.get(Show, show_id)
        if not show:
            await callback.answer("Показ не найден.", show_alert=True)
            return
        bookings = list(
            (
                await session.execute(
                    select(Booking).where(Booking.show_id == show_id, Booking.status == "active")
                )
            ).scalars().all()
        )

    if not bookings:
        await callback.answer("Нет активных броней для напоминания.", show_alert=True)
        return

    await callback.answer("Отправляю напоминания...")
    status_msg = await callback.message.answer(f"⏳ Отправляю напоминания ({len(bookings)} получателей)...")
    sent, failed = await send_manual_show_reminder(bot, show, bookings)
    await status_msg.edit_text(
        f"🔔 <b>Напоминания отправлены!</b>\n"
        f"✅ Доставлено: <b>{sent}</b>\n"
        f"⚠️ Не доставлено (бот заблокирован): <b>{failed}</b>"
    )


# ==================== ПРОВЕРКА БИЛЕТОВ И CHECK-IN ====================

async def send_booking_verification(target: Message, raw_code: str) -> None:
    """Общая функция проверки брони по коду (вызывается из /start verify_, /check и админки)."""
    code = raw_code.strip().upper()
    async with async_session_maker() as session:
        res = await session.execute(
            select(Booking)
            .options(selectinload(Booking.show), selectinload(Booking.user))
            .where(Booking.code == code)
        )
        booking = res.scalar_one_or_none()

    if not booking:
        await target.answer(
            f"🚫 <b>Код <code>{html.escape(code)}</code> не найден в базе!</b>\n"
            f"Проверьте правильность ввода или попросите зрителя открыть актуальный QR в «🎫 Мои брони»."
        )
        return

    handle = f" (@{booking.user.username})" if (booking.user and booking.user.username) else ""
    base_info = (
        f"🎭 <b>Спектакль:</b> {html.escape(booking.show.title)}\n"
        f"📅 <b>Показ:</b> {html.escape(format_show_dt(booking.show))}\n"
        f"👤 <b>Зритель:</b> {html.escape(booking.guest_name)}{html.escape(handle)}\n"
        f"💺 <b>Мест:</b> {plural_seats(booking.seats_count)}\n"
        f"🔑 <b>Код:</b> <code>{booking.code}</code>"
    )

    if booking.status == "active":
        await target.answer(
            f"✅ <b>БРОНЬ ДЕЙСТВИТЕЛЬНА</b>\n\n{base_info}",
            reply_markup=admin_checkin_kb(booking.id),
        )
    elif booking.status == "checked_in":
        ts = booking.checked_in_at.strftime("%d.%m.%Y %H:%M") if booking.checked_in_at else "—"
        await target.answer(
            f"☑️ <b>БИЛЕТ УЖЕ ИСПОЛЬЗОВАН (CHECK-IN)</b>\n"
            f"<i>Отметка входа: {ts}</i>\n\n{base_info}"
        )
    else:
        ts = booking.cancelled_at.strftime("%d.%m.%Y %H:%M") if booking.cancelled_at else "—"
        await target.answer(
            f"❌ <b>БРОНЬ ОТМЕНЕНА</b>\n"
            f"<i>Отменена: {ts}</i>\n\n{base_info}"
        )


@router.message(Command("check"), F.chat.type == ChatType.PRIVATE)
async def cmd_check_ticket(message: Message, command: CommandObject):
    if not command.args:
        await message.answer("🔍 Использование: <code>/check TEA-XXXXXX</code> (или отсканируйте QR камерой).")
        return
    await send_booking_verification(message, command.args)


@router.callback_query(F.data == "adm_verify")
async def cb_verify_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(VerifyTicketFSM.waiting_code)
    await callback.message.answer(
        "🔍 <b>Проверка билета</b>\n\n"
        "Введите код брони (например, <code>TEA-7K4M9P</code>).\n"
        "<i>Лайфхак: на входе можно просто навести обычную камеру телефона на QR-код зрителя — "
        "Telegram сам откроет бота и сразу покажет статус билета!</i>",
        reply_markup=cancel_fsm_kb(),
    )
    await callback.answer()


@router.message(VerifyTicketFSM.waiting_code, F.text)
async def fsm_verify_code(message: Message, state: FSMContext):
    await state.clear()
    await send_booking_verification(message, message.text)


@router.callback_query(F.data.startswith("adm_checkin:"))
async def cb_checkin_booking(callback: CallbackQuery):
    booking_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        res = await session.execute(
            select(Booking).options(selectinload(Booking.show)).where(Booking.id == booking_id)
        )
        booking = res.scalar_one_or_none()
        if not booking:
            await callback.answer("Бронь не найдена.", show_alert=True)
            return
        if booking.status == "checked_in":
            await callback.answer("Вход уже был отмечен ранее.", show_alert=True)
            return
        if booking.status == "cancelled":
            await callback.answer("Эта бронь отменена!", show_alert=True)
            return

        booking.status = "checked_in"
        booking.checked_in_at = get_now()
        booking.checked_in_by = callback.from_user.id
        await session.commit()

    ts = booking.checked_in_at.strftime("%H:%M")
    await callback.message.edit_text(
        f"☑️ <b>ВХОД ОТМЕЧЕН ({ts})</b>\n\n"
        f"🎭 {html.escape(booking.show.title)}\n"
        f"👤 {html.escape(booking.guest_name)} — {plural_seats(booking.seats_count)}\n"
        f"🔑 <code>{booking.code}</code>"
    )
    await callback.answer("Вход отмечен! ✅")


# ==================== РАССЫЛКА ОБЪЯВЛЕНИЙ ====================

@router.callback_query(F.data == "adm_broadcast")
async def cb_broadcast_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    shows_data = await _fetch_all_non_archived_shows()
    shows = [s for s, _ in shows_data]
    await callback.message.edit_text(
        "📢 <b>Рассылка объявления</b>\n\nКому отправить сообщение?",
        reply_markup=broadcast_target_kb(shows),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("bc_target:"))
async def cb_broadcast_target(callback: CallbackQuery, state: FSMContext):
    parts = callback.data.split(":")
    target_type = parts[1]
    show_id = int(parts[2]) if len(parts) > 2 else None

    await state.update_data(target_type=target_type, show_id=show_id)
    await state.set_state(BroadcastFSM.waiting_content)

    scope_label = "всем пользователям бота" if target_type == "all" else "зрителям, записанным на выбранный показ"
    await callback.message.edit_text(
        f"📢 Аудитория: <b>{scope_label}</b>.\n\n"
        f"Пришлите текст объявления (можно прикрепить фото с подписью):",
        reply_markup=cancel_fsm_kb(),
    )
    await callback.answer()


@router.message(BroadcastFSM.waiting_content, F.photo | F.text)
async def fsm_broadcast_content(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id if message.photo else None
    text_body = (message.caption if message.photo else message.text) or ""
    if not text_body.strip() and not photo_id:
        await message.answer("⚠️ Пришлите текст или фото с подписью.")
        return

    await state.update_data(bc_text=text_body.strip(), bc_photo=photo_id)
    await state.set_state(BroadcastFSM.confirming)

    preview = f"📢 <b>Предпросмотр объявления:</b>\n\n{html.escape(text_body.strip())}"
    if photo_id:
        await message.answer_photo(
            photo=photo_id,
            caption=preview[:1024],
            reply_markup=broadcast_confirm_kb(),
        )
    else:
        await message.answer(preview, reply_markup=broadcast_confirm_kb())


@router.callback_query(BroadcastFSM.confirming, F.data == "bc_send")
async def cb_broadcast_send(callback: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    await state.clear()

    target_type = data.get("target_type", "all")
    show_id = data.get("show_id")
    bc_text = data.get("bc_text", "")
    bc_photo = data.get("bc_photo")

    async with async_session_maker() as session:
        if target_type == "show" and show_id:
            res = await session.execute(
                select(Booking.user_id)
                .where(Booking.show_id == show_id, Booking.status == "active")
                .distinct()
            )
            recipients = [row[0] for row in res.all()]
        else:
            res = await session.execute(select(User.telegram_id))
            recipients = [row[0] for row in res.all()]

    await callback.answer("Запускаю рассылку...")
    status_msg = await callback.message.answer(f"⏳ Отправляю объявление ({len(recipients)} получателей)...")

    payload_text = f"📢 <b>Объявление от театра</b>\n\n{html.escape(bc_text)}" if bc_text else ""
    sent = 0
    blocked = 0
    errors = 0

    for uid in recipients:
        try:
            if bc_photo:
                await bot.send_photo(chat_id=uid, photo=bc_photo, caption=payload_text[:1024] or None)
            else:
                await bot.send_message(chat_id=uid, text=payload_text)
            sent += 1
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 0.5)
            try:
                if bc_photo:
                    await bot.send_photo(chat_id=uid, photo=bc_photo, caption=payload_text[:1024] or None)
                else:
                    await bot.send_message(chat_id=uid, text=payload_text)
                sent += 1
            except Exception:
                errors += 1
        except (TelegramForbiddenError, TelegramBadRequest):
            blocked += 1
        except Exception as e:
            logger.warning(f"Ошибка рассылки uid={uid}: {e}")
            errors += 1
        await asyncio.sleep(0.05)

    await status_msg.edit_text(
        f"✅ <b>Рассылка завершена!</b>\n\n"
        f"• Доставлено: <b>{sent}</b>\n"
        f"• Заблокировали бота: <b>{blocked}</b>\n"
        f"• Прочие ошибки: <b>{errors}</b>"
    )


# ==================== ЛОГИ ====================

@router.message(Command("logs"), F.chat.type == ChatType.PRIVATE)
async def cmd_logs(message: Message):
    if not os.path.exists("bot.log"):
        await message.answer("📄 Файл логов пока пуст.")
        return
    await message.answer_document(FSInputFile("bot.log"), caption="📄 Логи ChaiBot")


@router.callback_query(F.data == "adm_logs")
async def cb_logs(callback: CallbackQuery):
    if not os.path.exists("bot.log"):
        await callback.answer("Файл логов пока пуст.", show_alert=True)
        return
    await callback.answer("Отправляю bot.log...")
    await callback.message.answer_document(FSInputFile("bot.log"), caption="📄 Логи ChaiBot")
