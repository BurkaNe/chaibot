import asyncio
import html
from datetime import timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter, TelegramBadRequest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from config import get_now, logger, THEATER_NAME
from database import async_session_maker
from models import Booking, Show, User
from services.phrases import plural_seats
from services.rich_formatter import format_show_dt


async def _send_safe(bot: Bot, user_id: int, text: str) -> bool:
    try:
        await bot.send_message(chat_id=user_id, text=text)
        return True
    except TelegramRetryAfter as e:
        await asyncio.sleep(e.retry_after + 0.5)
        try:
            await bot.send_message(chat_id=user_id, text=text)
            return True
        except Exception:
            return False
    except (TelegramForbiddenError, TelegramBadRequest):
        return False
    except Exception as e:
        logger.warning(f"⚠️ Не удалось отправить напоминание user_id={user_id}: {e}")
        return False


async def reminders_loop(bot: Bot) -> None:
    """
    Фоновая задача: каждые 10 минут проверяет предстоящие показы
    и рассылает автоматические напоминания за ~24 часа и за ~2 часа до начала.
    """
    logger.info("🔔 Фоновый планировщик напоминаний о показах запущен")
    while True:
        try:
            await _process_due_reminders(bot)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error(f"❌ Ошибка в reminders_loop: {e}", exc_info=True)
        await asyncio.sleep(600)


async def _process_due_reminders(bot: Bot) -> None:
    now = get_now()
    horizon_24h = now + timedelta(hours=24, minutes=15)
    horizon_2h = now + timedelta(hours=2, minutes=15)

    async with async_session_maker() as session:
        res = await session.execute(
            select(Booking)
            .join(Show, Booking.show_id == Show.id)
            .join(User, Booking.user_id == User.telegram_id)
            .options(selectinload(Booking.show), selectinload(Booking.user))
            .where(
                Booking.status == "active",
                Show.is_archived == False,  # noqa: E712
                Show.show_datetime > now,
                Show.show_datetime <= horizon_24h,
                User.notifications_enabled == True,  # noqa: E712
            )
        )
        bookings = list(res.scalars().all())

        sent_count = 0
        for b in bookings:
            show = b.show
            delta = show.show_datetime - now
            safe_title = html.escape(show.title)
            safe_venue = html.escape(show.venue)
            dt_str = html.escape(format_show_dt(show))

            # Напоминание за 2 часа
            if delta <= timedelta(hours=2, minutes=15) and not b.reminded_2h:
                text = (
                    f"⏰ <b>Уже через пару часов — спектакль «{safe_title}»!</b>\n\n"
                    f"📅 <b>Начало:</b> {dt_str}\n"
                    f"📍 <b>Место:</b> {safe_venue}\n"
                    f"💺 <b>Ваша бронь:</b> {plural_seats(b.seats_count)} • код <code>{b.code}</code>\n\n"
                    f"Не забудьте подготовить QR-билет в разделе «🎫 Мои брони». До скорой встречи в театре «{html.escape(THEATER_NAME)}»! 🎭"
                )
                await _send_safe(bot, b.user_id, text)
                b.reminded_2h = True
                b.reminded_24h = True
                sent_count += 1
                await asyncio.sleep(0.05)

            # Напоминание за 24 часа
            elif delta > timedelta(hours=2, minutes=15) and not b.reminded_24h:
                text = (
                    f"🔔 <b>Напоминаем о спектакле завтра!</b>\n\n"
                    f"🎭 <b>{safe_title}</b>\n"
                    f"📅 <b>Когда:</b> {dt_str}\n"
                    f"📍 <b>Где:</b> {safe_venue}\n"
                    f"💺 <b>Ваша бронь:</b> {plural_seats(b.seats_count)} • код <code>{b.code}</code>\n\n"
                    f"Если планы изменились — пожалуйста, отмените бронь в меню, чтобы место досталось другим зрителям 🍃"
                )
                await _send_safe(bot, b.user_id, text)
                b.reminded_24h = True
                sent_count += 1
                await asyncio.sleep(0.05)

        if sent_count:
            await session.commit()
            logger.info(f"🔔 Автоматически отправлено напоминаний: {sent_count}")


async def send_manual_show_reminder(bot: Bot, show: Show, bookings: list[Booking]) -> tuple[int, int]:
    """Ручная рассылка напоминания всем гостям с активной бронью на конкретный показ."""
    sent = 0
    failed = 0
    safe_title = html.escape(show.title)
    safe_venue = html.escape(show.venue)
    dt_str = html.escape(format_show_dt(show))

    for b in bookings:
        text = (
            f"🔔 <b>Напоминание о показе «{safe_title}»</b>\n\n"
            f"📅 <b>Когда:</b> {dt_str}\n"
            f"📍 <b>Место:</b> {safe_venue}\n"
            f"💺 <b>Ваши места:</b> {plural_seats(b.seats_count)} • код <code>{b.code}</code>\n\n"
            f"Ждём вас в театре «{html.escape(THEATER_NAME)}»! Покажите QR-билет из «🎫 Мои брони» на входе 🎭"
        )
        ok = await _send_safe(bot, b.user_id, text)
        if ok:
            sent += 1
        else:
            failed += 1
        await asyncio.sleep(0.05)

    return sent, failed
