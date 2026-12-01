import io
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

from models import Show, Booking
from services.rich_formatter import format_show_dt

STATUS_RU = {
    "active": "Активна",
    "checked_in": "Прошёл (Check-in)",
    "cancelled": "Отменена",
}


def build_show_guests_xlsx(show: Show, bookings: list[Booking]) -> bytes:
    """Формирует аккуратный Excel-список зрителей для показа."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Список гостей"

    # Заголовок показа
    ws.merge_cells("A1:G1")
    ws["A1"] = f"Спектакль: {show.title} — {format_show_dt(show)} ({show.venue})"
    ws["A1"].font = Font(bold=True, size=13, color="1B4332")

    headers = ["Код брони", "Имя зрителя", "Telegram", "Мест", "Статус", "Создана", "Вход (Check-in)"]
    header_fill = PatternFill("solid", fgColor="1B4332")
    header_font = Font(bold=True, color="FFFFFF")

    ws.append([])
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=3, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for b in bookings:
        tg_handle = f"@{b.user.username}" if (b.user and b.user.username) else str(b.user_id)
        ws.append([
            b.code,
            b.guest_name,
            tg_handle,
            b.seats_count,
            STATUS_RU.get(b.status, b.status),
            b.created_at.strftime("%d.%m.%Y %H:%M") if b.created_at else "",
            b.checked_in_at.strftime("%d.%m.%Y %H:%M") if b.checked_in_at else "—",
        ])

    widths = [16, 26, 20, 10, 20, 18, 18]
    for idx, w in enumerate(widths, start=1):
        col_letter = chr(64 + idx)
        ws.column_dimensions[col_letter].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
