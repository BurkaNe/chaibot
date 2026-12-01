import io
import secrets
import qrcode
from PIL import Image, ImageDraw, ImageFont

# Алфавит без визуально похожих символов (0/O, 1/I/L)
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def generate_booking_code(prefix: str = "TEA", length: int = 6) -> str:
    """Генерирует уникальный читаемый код брони вида TEA-7K4M9P."""
    body = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(length))
    return f"{prefix}-{body}"


def build_ticket_qr_png(payload: str, code_label: str, subtitle: str = "") -> bytes:
    """
    Генерирует аккуратный PNG с QR-кодом и подписью кода брони внизу.
    Payload обычно содержит deep-link: https://t.me/<bot>?start=verify_<CODE>
    """
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=3,
    )
    qr.add_data(payload)
    qr.make(fit=True)

    qr_img = qr.make_image(fill_color="#1B4332", back_color="#FFFFFF").convert("RGB")
    qr_w, qr_h = qr_img.size

    footer_h = 84 if subtitle else 58
    canvas = Image.new("RGB", (qr_w, qr_h + footer_h), "#FFFFFF")
    canvas.paste(qr_img, (0, 0))

    draw = ImageDraw.Draw(canvas)
    try:
        font_code = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 24)
        font_sub = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14)
    except OSError:
        font_code = ImageFont.load_default()
        font_sub = ImageFont.load_default()

    # Тонкий разделитель
    draw.line([(24, qr_h + 4), (qr_w - 24, qr_h + 4)], fill="#D8F3DC", width=2)

    # Код по центру
    bbox = draw.textbbox((0, 0), code_label, font=font_code)
    text_w = bbox[2] - bbox[0]
    draw.text(((qr_w - text_w) // 2, qr_h + 14), code_label, fill="#1B4332", font=font_code)

    if subtitle:
        short_sub = subtitle[:42]
        bbox2 = draw.textbbox((0, 0), short_sub, font=font_sub)
        sub_w = bbox2[2] - bbox2[0]
        draw.text(((qr_w - sub_w) // 2, qr_h + 48), short_sub, fill="#52796F", font=font_sub)

    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    return buf.getvalue()
