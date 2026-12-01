from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from config import MAX_SEATS_PER_BOOKING, DEFAULT_SEATS_LIMIT
from models import Show, Booking, User
from services.roles import role_registry
from services.rich_formatter import format_show_dt_short
from services.phrases import plural_seats

# Константы текстов кнопок главного меню
BTN_BOOK = "🎭 Записаться на спектакль"
BTN_INFO = "ℹ️ Информация о показах"
BTN_MY_BOOKINGS = "🎫 Мои брони"
BTN_CANCEL_BOOKING = "❌ Отменить бронь"
BTN_HELP = "🆘 Помощь"
BTN_ADMIN_STATS = "📊 Статистика"
BTN_ADMIN_PANEL = "⚙️ Админ-панель"


def main_menu_kb(user_id: int) -> ReplyKeyboardMarkup:
    """Главное меню с учётом уровня доступа (зритель / админ / владелец)."""
    rows = [
        [KeyboardButton(text=BTN_BOOK), KeyboardButton(text=BTN_INFO)],
        [KeyboardButton(text=BTN_MY_BOOKINGS), KeyboardButton(text=BTN_CANCEL_BOOKING)],
        [KeyboardButton(text=BTN_HELP)],
    ]
    if role_registry.is_admin(user_id):
        rows.append([KeyboardButton(text=BTN_ADMIN_STATS), KeyboardButton(text=BTN_ADMIN_PANEL)])

    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def cancel_fsm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="✖️ Отмена", callback_data="fsm_cancel")]]
    )


def help_kb(notifications_enabled: bool) -> InlineKeyboardMarkup:
    notif_label = "🔔 Напоминания о показах: ВКЛ" if notifications_enabled else "🔕 Напоминания о показах: ВЫКЛ"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=notif_label, callback_data="toggle_user_notif")],
            [InlineKeyboardButton(text="🎭 Открыть афишу", callback_data="open_shows_list")],
        ]
    )


def shows_list_kb(
    shows_with_booked: list[tuple[Show, int]],
    mode: str = "info",
) -> InlineKeyboardMarkup:
    """
    Список показов:
    - mode="info": открытие Rich-карточки показа
    - mode="book": переход сразу к выбору количества мест
    """
    buttons = []
    for show, booked in shows_with_booked:
        free = max(0, show.max_seats - booked)
        dt_short = format_show_dt_short(show)
        if not show.is_active:
            badge = "🔒 закрыто"
        elif free == 0:
            badge = "🔴 мест нет"
        else:
            badge = f"🟢 {free}/{show.max_seats}"

        cb_prefix = "show_info" if mode == "info" else "book_show"
        buttons.append([
            InlineKeyboardButton(
                text=f"{dt_short} • {show.title[:24]} ({badge})",
                callback_data=f"{cb_prefix}:{show.id}",
            )
        ])

    if mode == "info":
        buttons.append([InlineKeyboardButton(text="🔄 Обновить афишу", callback_data="open_shows_list")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def show_card_kb(show: Show, free_seats: int) -> InlineKeyboardMarkup:
    buttons = []
    if show.is_active and free_seats > 0:
        buttons.append([
            InlineKeyboardButton(
                text=f"🎭 Записаться (свободно {free_seats})",
                callback_data=f"book_show:{show.id}",
            )
        ])
    buttons.append([
        InlineKeyboardButton(text="🔄 Обновить места", callback_data=f"show_info:{show.id}"),
        InlineKeyboardButton(text="📋 Вся афиша", callback_data="open_shows_list"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def seats_choice_kb(show_id: int, free_seats: int) -> InlineKeyboardMarkup:
    max_pick = min(MAX_SEATS_PER_BOOKING, free_seats)
    row = [
        InlineKeyboardButton(text=f"{n}", callback_data=f"book_seats:{show_id}:{n}")
        for n in range(1, max_pick + 1)
    ]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            row,
            [InlineKeyboardButton(text="⬅️ К выбору показа", callback_data="book_back_shows")],
            [InlineKeyboardButton(text="✖️ Отмена", callback_data="fsm_cancel")],
        ]
    )


def guest_name_kb(default_name: str) -> InlineKeyboardMarkup:
    short_name = default_name[:32]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"👤 Использовать «{short_name}»", callback_data="book_use_tg_name")],
            [InlineKeyboardButton(text="✖️ Отмена", callback_data="fsm_cancel")],
        ]
    )


def booking_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить бронь", callback_data="book_confirm")],
            [InlineKeyboardButton(text="✖️ Отмена", callback_data="fsm_cancel")],
        ]
    )


def ticket_actions_kb(booking_id: int, show_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="ℹ️ Карточка показа", callback_data=f"show_info:{show_id}")],
            [InlineKeyboardButton(text="❌ Отменить эту бронь", callback_data=f"cancel_ask:{booking_id}")],
        ]
    )


def my_bookings_kb(bookings: list[Booking], cancel_mode: bool = False) -> InlineKeyboardMarkup:
    buttons = []
    for b in bookings:
        dt_short = format_show_dt_short(b.show)
        label = f"{dt_short} • {b.show.title[:20]} ({plural_seats(b.seats_count)})"
        if cancel_mode:
            buttons.append([
                InlineKeyboardButton(text=f"❌ {label}", callback_data=f"cancel_ask:{b.id}")
            ])
        else:
            buttons.append([
                InlineKeyboardButton(text=f"📱 QR • {label}", callback_data=f"show_qr:{b.id}"),
                InlineKeyboardButton(text="❌", callback_data=f"cancel_ask:{b.id}"),
            ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def cancel_confirm_kb(booking_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Да, отменить", callback_data=f"cancel_yes:{booking_id}"),
                InlineKeyboardButton(text="⬅️ Оставить бронь", callback_data="cancel_no"),
            ]
        ]
    )


# ==================== АДМИН И ВЛАДЕЛЕЦ ====================

def admin_panel_kb(is_owner: bool) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="🎭 Управление показами", callback_data="adm_shows")],
        [
            InlineKeyboardButton(text="📊 Статистика", callback_data="adm_stats"),
            InlineKeyboardButton(text="🔍 Проверить билет", callback_data="adm_verify"),
        ],
        [InlineKeyboardButton(text="📢 Сделать объявление", callback_data="adm_broadcast")],
        [InlineKeyboardButton(text="📄 Скачать логи", callback_data="adm_logs")],
    ]
    if is_owner:
        rows.append([InlineKeyboardButton(text="👑 Управление админами", callback_data="own_admins")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_stats_kb(shows: list[Show]) -> InlineKeyboardMarkup:
    rows = []
    for s in shows[:8]:
        rows.append([
            InlineKeyboardButton(
                text=f"📥 Excel: {format_show_dt_short(s)} {s.title[:18]}",
                callback_data=f"adm_export:{s.id}",
            )
        ])
    rows.append([
        InlineKeyboardButton(text="🔄 Обновить статистику", callback_data="adm_stats"),
        InlineKeyboardButton(text="⚙️ Админ-панель", callback_data="adm_home"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_shows_kb(shows_with_booked: list[tuple[Show, int]]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="➕ Создать новый показ", callback_data="adm_show_create")]]
    for show, booked in shows_with_booked:
        dot = "🟢" if show.is_active else "🔒"
        rows.append([
            InlineKeyboardButton(
                text=f"{dot} {format_show_dt_short(show)} • {show.title[:20]} ({booked}/{show.max_seats})",
                callback_data=f"adm_show:{show.id}",
            )
        ])
    rows.append([InlineKeyboardButton(text="⬅️ В админ-панель", callback_data="adm_home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_show_detail_kb(show: Show) -> InlineKeyboardMarkup:
    toggle_text = "🔒 Закрыть запись" if show.is_active else "🔓 Открыть запись"
    photo_row = [InlineKeyboardButton(text="🖼 Заменить фото", callback_data=f"adm_edit_photo:{show.id}")]
    if show.photo_file_id:
        photo_row.append(InlineKeyboardButton(text="🗑 Убрать фото", callback_data=f"adm_del_photo:{show.id}"))
    else:
        photo_row = [InlineKeyboardButton(text="🖼 Добавить фото афиши", callback_data=f"adm_edit_photo:{show.id}")]

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👁 Предпросмотр (Rich)", callback_data=f"adm_preview:{show.id}")],
            [
                InlineKeyboardButton(text=f"💺 Лимит мест ({show.max_seats})", callback_data=f"adm_edit_limit:{show.id}"),
                InlineKeyboardButton(text=toggle_text, callback_data=f"adm_toggle_show:{show.id}"),
            ],
            [
                InlineKeyboardButton(text="✏️ Название / описание", callback_data=f"adm_edit_desc:{show.id}"),
                InlineKeyboardButton(text="📅 Дата / место", callback_data=f"adm_edit_dt:{show.id}"),
            ],
            photo_row,
            [
                InlineKeyboardButton(text="📋 Список гостей", callback_data=f"adm_guests:{show.id}"),
                InlineKeyboardButton(text="📥 Excel", callback_data=f"adm_export:{show.id}"),
            ],
            [InlineKeyboardButton(text="🔔 Напомнить записанным", callback_data=f"adm_remind:{show.id}")],
            [InlineKeyboardButton(text="🗑 Удалить показ", callback_data=f"adm_del_show_ask:{show.id}")],
            [InlineKeyboardButton(text="⬅️ К списку показов", callback_data="adm_shows")],
        ]
    )


def admin_seat_limit_preset_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=f"✅ Оставить {DEFAULT_SEATS_LIMIT}", callback_data=f"adm_limit_val:{DEFAULT_SEATS_LIMIT}"),
                InlineKeyboardButton(text="40", callback_data="adm_limit_val:40"),
                InlineKeyboardButton(text="80", callback_data="adm_limit_val:80"),
                InlineKeyboardButton(text="100", callback_data="adm_limit_val:100"),
            ],
            [InlineKeyboardButton(text="✖️ Отмена", callback_data="fsm_cancel")],
        ]
    )


def admin_skip_photo_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⏭ Пропустить (без фото)", callback_data="adm_skip_photo")],
            [InlineKeyboardButton(text="✖️ Отмена", callback_data="fsm_cancel")],
        ]
    )


def admin_delete_show_confirm_kb(show_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"adm_del_show_yes:{show_id}"),
                InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"adm_show:{show_id}"),
            ]
        ]
    )


def admin_checkin_kb(booking_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Отметить вход (Check-in)", callback_data=f"adm_checkin:{booking_id}")],
            [InlineKeyboardButton(text="🔍 Проверить другой код", callback_data="adm_verify")],
        ]
    )


def broadcast_target_kb(shows: list[Show]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="👥 Всем пользователям бота", callback_data="bc_target:all")]]
    for s in shows[:8]:
        rows.append([
            InlineKeyboardButton(
                text=f"🎭 Записанным на: {format_show_dt_short(s)} {s.title[:18]}",
                callback_data=f"bc_target:show:{s.id}",
            )
        ])
    rows.append([InlineKeyboardButton(text="✖️ Отмена", callback_data="fsm_cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def broadcast_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Отправить рассылку", callback_data="bc_send")],
            [InlineKeyboardButton(text="✖️ Отмена", callback_data="fsm_cancel")],
        ]
    )


def owner_admins_kb(admins: list[User]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="➕ Добавить администратора", callback_data="own_add_admin")]]
    for adm in admins:
        name = adm.full_name or adm.first_name or str(adm.telegram_id)
        tag = f" (@{adm.username})" if adm.username else ""
        rows.append([
            InlineKeyboardButton(
                text=f"❌ Снять: {name[:20]}{tag}",
                callback_data=f"own_rem_admin:{adm.telegram_id}",
            )
        ])
    rows.append([InlineKeyboardButton(text="⬅️ В админ-панель", callback_data="adm_home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
