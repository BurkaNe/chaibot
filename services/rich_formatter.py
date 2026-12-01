import html
from typing import Any

from aiogram import Bot
from aiogram.types import (
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    InputMediaPhoto,
    InputRichMessage,
    InputRichMessageMedia,
    InputRichBlockSectionHeading,
    InputRichBlockParagraph,
    InputRichBlockDivider,
    InputRichBlockTable,
    InputRichBlockFooter,
    RichBlockTableCell,
    RichTextBold,
    RichTextItalic,
)

from config import THEATER_NAME, logger
from models import Show
from services.phrases import plural_seats

DAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
MONTHS_RU = [
    "",
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]


def format_show_dt(show: Show) -> str:
    dt = show.show_datetime
    day_name = DAYS_RU[dt.weekday()]
    month_name = MONTHS_RU[dt.month]
    return f"{dt.day} {month_name} ({day_name}) в {dt.strftime('%H:%M')}"


def format_show_dt_short(show: Show) -> str:
    return show.show_datetime.strftime("%d.%m в %H:%M")


def _seats_badge(free_seats: int, max_seats: int, is_active: bool) -> str:
    if not is_active:
        return "🔒 Запись закрыта"
    if free_seats <= 0:
        return f"🔴 Аншлаг (0 из {max_seats})"
    if free_seats <= 10:
        return f"🟡 Осталось {plural_seats(free_seats)} из {max_seats}"
    return f"🟢 Свободно {plural_seats(free_seats)} из {max_seats}"


def build_show_rich_message(
    show: Show,
    booked_seats: int,
) -> tuple[InputRichMessage, str]:
    """
    Собирает нативное Rich Message (Bot API 10.1–10.5 / aiogram 3.34.0) для карточки показа,
    включая встроенное фото афиши через <img src="tg://photo?id=poster">, если оно задано.
    Возвращает кортеж (InputRichMessage, fallback_html).
    """
    free_seats = max(0, show.max_seats - booked_seats)
    safe_title = html.escape(show.title)
    safe_venue = html.escape(show.venue or "Уточняется")
    safe_dt = html.escape(format_show_dt(show))
    safe_status = html.escape(_seats_badge(free_seats, show.max_seats, show.is_active))
    safe_desc = html.escape(show.description.strip()) if show.description else ""

    media_list: list[InputRichMessageMedia] | None = None
    photo_tag = ""
    if show.photo_file_id:
        photo_tag = '<img src="tg://photo?id=poster"><br>'
        media_list = [
            InputRichMessageMedia(
                id="poster",
                media=InputMediaPhoto(media=show.photo_file_id),
            )
        ]

    desc_block_rich = (
        f"<blockquote>{safe_desc.replace(chr(10), '<br>')}</blockquote>"
        if safe_desc
        else "<p><i>Описание спектакля скоро появится.</i></p>"
    )

    rich_html = (
        f"{photo_tag}"
        f"<h2>🎭 {safe_title}</h2>"
        f"<p><b>📅 Дата и время:</b> {safe_dt}<br>"
        f"<b>📍 Место:</b> {safe_venue}<br>"
        f"<b>🎟 Вход:</b> свободный (по предварительной записи)<br>"
        f"<b>💺 Места:</b> {safe_status}</p>"
        f"<hr>"
        f"{desc_block_rich}"
        f"<p><i>Студенческий театр «{html.escape(THEATER_NAME)}»</i></p>"
    )

    fallback_html = (
        f"🎭 <b>{safe_title}</b>\n\n"
        f"📅 <b>Дата и время:</b> {safe_dt}\n"
        f"📍 <b>Место:</b> {safe_venue}\n"
        f"🎟 <b>Вход:</b> свободный (по предварительной записи)\n"
        f"💺 <b>Места:</b> {safe_status}\n"
    )
    if safe_desc:
        fallback_html += f"\n<blockquote>{safe_desc}</blockquote>\n"
    fallback_html += f"\n<i>Студенческий театр «{html.escape(THEATER_NAME)}»</i>"

    rich_msg = InputRichMessage(html=rich_html, media=media_list)
    return rich_msg, fallback_html


def build_schedule_overview_rich_message(
    shows_with_booked: list[tuple[Show, int]],
) -> tuple[InputRichMessage, str]:
    """Сводная Rich-афиша с таблицей всех ближайших показов и свободными местами."""
    blocks: list[Any] = [
        InputRichBlockSectionHeading(
            text=RichTextBold(text=f"🎭 Афиша театра «{THEATER_NAME}»"),
            size=2,
        ),
        InputRichBlockParagraph(
            text=RichTextItalic(
                text="Вход свободный, количество мест ограничено. Выберите показ ниже, чтобы открыть подробную карточку или записаться."
            )
        ),
    ]

    rows = [[
        RichBlockTableCell(text=RichTextBold(text="Когда"), is_header=True, align="center", valign="middle"),
        RichBlockTableCell(text=RichTextBold(text="Спектакль"), is_header=True, align="left", valign="middle"),
        RichBlockTableCell(text=RichTextBold(text="Свободно"), is_header=True, align="center", valign="middle"),
    ]]

    fallback_lines = [f"🎭 <b>Афиша театра «{html.escape(THEATER_NAME)}»</b>\n"]

    for show, booked in shows_with_booked:
        free = max(0, show.max_seats - booked)
        dt_short = format_show_dt_short(show)
        if not show.is_active:
            seat_cell = "🔒 Закрыто"
        elif free == 0:
            seat_cell = f"🔴 0/{show.max_seats}"
        elif free <= 10:
            seat_cell = f"🟡 {free}/{show.max_seats}"
        else:
            seat_cell = f"🟢 {free}/{show.max_seats}"

        rows.append([
            RichBlockTableCell(text=dt_short, align="center", valign="middle"),
            RichBlockTableCell(text=show.title, align="left", valign="middle"),
            RichBlockTableCell(text=RichTextBold(text=seat_cell), align="center", valign="middle"),
        ])

        fallback_lines.append(
            f"• <b>{html.escape(show.title)}</b> — {html.escape(dt_short)} ({seat_cell})"
        )

    blocks.append(
        InputRichBlockTable(
            cells=rows,
            is_bordered=True,
            is_striped=True,
        )
    )
    blocks.append(
        InputRichBlockFooter(text=f"Театр «{THEATER_NAME}» • Обновляется в реальном времени")
    )

    return InputRichMessage(blocks=blocks), "\n".join(fallback_lines)


def build_admin_stats_rich_message(
    metrics: dict[str, Any],
    total_users: int,
    notif_users: int,
    total_active_bookings: int,
    total_booked_seats: int,
    total_checked_in_seats: int,
    shows_stats: list[dict[str, Any]],
) -> tuple[InputRichMessage, str]:
    """Красивая Rich-статистика для администраторов и владельца с таблицей показов."""
    blocks: list[Any] = [
        InputRichBlockSectionHeading(
            text=RichTextBold(text=f"📊 Статистика театра «{THEATER_NAME}»"),
            size=2,
        ),
        InputRichBlockParagraph(
            text=(
                f"👥 Пользователей в базе: {total_users} (уведомления вкл.: {notif_users})\n"
                f"🎫 Активных броней: {total_active_bookings} • Забронировано мест: {total_booked_seats}\n"
                f"✅ Прошли на вход (Check-in): {total_checked_in_seats} мест"
            )
        ),
        InputRichBlockDivider(),
        InputRichBlockParagraph(
            text=RichTextItalic(
                text=(
                    f"⚡ Активность сегодня ({metrics['today_date']}): "
                    f"DAU {metrics['dau']} | запросов {metrics['daily_requests']} | пик {metrics['peak_hour']}\n"
                    f"🚀 Всего с запуска ({metrics['boot_time']}): "
                    f"{metrics['total_requests']} ({metrics['total_messages']} сообщ. / {metrics['total_callbacks']} нажатий)"
                )
            )
        ),
    ]

    fallback_lines = [
        f"📊 <b>Статистика театра «{html.escape(THEATER_NAME)}»</b>\n",
        f"👥 Пользователей в БД: <b>{total_users}</b> (уведомления: {notif_users})",
        f"🎫 Активных броней: <b>{total_active_bookings}</b> (мест: <b>{total_booked_seats}</b>)",
        f"✅ Прошли на вход: <b>{total_checked_in_seats}</b> мест",
        f"⚡ DAU сегодня: <b>{metrics['dau']}</b> | Запросов: <b>{metrics['daily_requests']}</b>\n",
    ]

    if shows_stats:
        rows = [[
            RichBlockTableCell(text=RichTextBold(text="Показ"), is_header=True, align="left", valign="middle"),
            RichBlockTableCell(text=RichTextBold(text="Занято"), is_header=True, align="center", valign="middle"),
            RichBlockTableCell(text=RichTextBold(text="Своб."), is_header=True, align="center", valign="middle"),
            RichBlockTableCell(text=RichTextBold(text="Вход"), is_header=True, align="center", valign="middle"),
        ]]
        for item in shows_stats:
            status_dot = "🟢" if item["is_active"] else "🔒"
            label = f"{status_dot} {item['dt_short']} {item['title'][:22]}"
            rows.append([
                RichBlockTableCell(text=label, align="left", valign="middle"),
                RichBlockTableCell(text=RichTextBold(text=f"{item['booked']}/{item['max_seats']}"), align="center", valign="middle"),
                RichBlockTableCell(text=str(item["free"]), align="center", valign="middle"),
                RichBlockTableCell(text=str(item["checked_in"]), align="center", valign="middle"),
            ])
            fallback_lines.append(
                f"• {status_dot} <b>{html.escape(item['title'])}</b> ({item['dt_short']}): "
                f"занято <b>{item['booked']}/{item['max_seats']}</b>, свободно {item['free']}, вход {item['checked_in']}"
            )

        blocks.append(
            InputRichBlockTable(
                cells=rows,
                is_bordered=True,
                is_striped=True,
            )
        )
    else:
        blocks.append(
            InputRichBlockParagraph(text=RichTextItalic(text="Пока нет созданных показов."))
        )
        fallback_lines.append("<i>Пока нет созданных показов.</i>")

    blocks.append(InputRichBlockFooter(text=f"ChaiBot • {THEATER_NAME}"))
    return InputRichMessage(blocks=blocks), "\n".join(fallback_lines)


async def send_rich_safe(
    bot: Bot,
    chat_id: int,
    rich_message: InputRichMessage,
    fallback_html: str,
    photo_file_id: str | None = None,
    reply_markup: InlineKeyboardMarkup | ReplyKeyboardMarkup | None = None,
):
    """
    Отправляет нативное Rich Message (aiogram 3.34.0 / Bot API 10.5).
    При любой ошибке Telegram API аккуратно откатывается на обычное HTML-сообщение или фото.
    """
    try:
        return await bot.send_rich_message(
            chat_id=chat_id,
            rich_message=rich_message,
            reply_markup=reply_markup,
        )
    except Exception as e:
        logger.warning(f"⚠️ Rich Message fallback для chat_id={chat_id}: {e}")
        if photo_file_id:
            try:
                return await bot.send_photo(
                    chat_id=chat_id,
                    photo=photo_file_id,
                    caption=fallback_html[:1024],
                    reply_markup=reply_markup,
                )
            except Exception as photo_err:
                logger.warning(f"⚠️ Photo fallback не удался: {photo_err}")
        return await bot.send_message(
            chat_id=chat_id,
            text=fallback_html,
            reply_markup=reply_markup,
        )
