import html
from aiogram import Router, F
from aiogram.enums import ChatType
from aiogram.filters import CommandStart, Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery

from config import THEATER_NAME, SUPPORT_CONTACT
from database import async_session_maker
from keyboards import main_menu_kb, help_kb, BTN_HELP
from models import User
from services.roles import role_registry
from handlers.admin import send_booking_verification

router = Router()


@router.message(CommandStart(), F.chat.type == ChatType.PRIVATE)
async def cmd_start(message: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    args = (command.args or "").strip()

    # Deep-link проверка QR-билета: https://t.me/<bot>?start=verify_<CODE>
    if args.startswith("verify_"):
        code = args.removeprefix("verify_").strip().upper()
        if role_registry.is_admin(user_id):
            await send_booking_verification(message, code)
            return
        await message.answer(
            "🎟 Этот QR-код предназначен для проверки билета организаторами на входе.\n"
            "Свои брони и билеты вы всегда можете открыть через кнопку «🎫 Мои брони» ниже!",
            reply_markup=main_menu_kb(user_id),
        )
        return

    safe_name = html.escape(message.from_user.first_name or "друг")
    welcome_text = (
        f"🎭 <b>Добро пожаловать в студенческий театр «{html.escape(THEATER_NAME)}», {safe_name}!</b>\n\n"
        f"Вход на наши спектакли свободный, но количество мест в зале ограничено.\n"
        f"Через этого бота вы можете занять место для себя и друзей — это займёт меньше минуты.\n\n"
        f"👇 Выберите нужное действие в меню ниже:"
    )
    await message.answer(welcome_text, reply_markup=main_menu_kb(user_id))


@router.message(Command("help"), F.chat.type == ChatType.PRIVATE)
@router.message(F.text == BTN_HELP, F.chat.type == ChatType.PRIVATE)
async def cmd_help(message: Message, state: FSMContext):
    await state.clear()
    async with async_session_maker() as session:
        user = await session.get(User, message.from_user.id)
        notif_on = user.notifications_enabled if user else True

    text = (
        f"🆘 <b>Помощь и частые вопросы</b>\n\n"
        f"• <b>Как записаться?</b> Нажмите «🎭 Записаться на спектакль», выберите показ и количество мест — бот сразу пришлёт QR-билет.\n"
        f"• <b>Нужно ли печатать билет?</b> Нет, достаточно показать QR-код или код брони с экрана телефона на входе.\n"
        f"• <b>Изменились планы?</b> Откройте «❌ Отменить бронь» — так ваши места смогут занять другие зрители.\n"
        f"• <b>Напоминания:</b> бот сам напомнит о спектакле за 24 часа и за 2 часа до начала (можно выключить кнопкой ниже).\n\n"
        f"💬 Проблемы с ботом или есть вопрос — пишите {html.escape(SUPPORT_CONTACT)}"
    )
    await message.answer(text, reply_markup=help_kb(notif_on))


@router.callback_query(F.data == "toggle_user_notif")
async def cb_toggle_user_notif(callback: CallbackQuery):
    async with async_session_maker() as session:
        user = await session.get(User, callback.from_user.id)
        if not user:
            await callback.answer("Нажмите /start для инициализации профиля.", show_alert=True)
            return
        user.notifications_enabled = not user.notifications_enabled
        new_val = user.notifications_enabled
        await session.commit()

    await callback.message.edit_reply_markup(reply_markup=help_kb(new_val))
    status_str = "включены 🔔" if new_val else "выключены 🔕"
    await callback.answer(f"Напоминания о показах {status_str}")


@router.callback_query(F.data == "fsm_cancel")
async def cb_fsm_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        await callback.message.edit_text("✖️ Действие отменено. Выберите нужный пункт в меню ниже.")
    except Exception:
        await callback.message.answer(
            "✖️ Действие отменено.",
            reply_markup=main_menu_kb(callback.from_user.id),
        )
    await callback.answer("Отменено")
