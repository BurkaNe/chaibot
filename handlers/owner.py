import html
from aiogram import Router, F, Bot
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery, MessageOriginUser
from sqlalchemy import select

from config import OWNER_ID
from database import async_session_maker
from filters.roles import IsOwnerFilter
from keyboards import main_menu_kb, owner_admins_kb, cancel_fsm_kb
from models import User
from services.roles import role_registry

router = Router()
router.message.filter(IsOwnerFilter())
router.callback_query.filter(IsOwnerFilter())


class OwnerAdminFSM(StatesGroup):
    waiting_target = State()


async def _render_admins_menu() -> tuple[str, list[User]]:
    async with async_session_maker() as session:
        admins = await role_registry.list_admins(session)

    lines = [
        "👑 <b>Управление администраторами</b>\n",
        f"• <b>Владелец:</b> <code>{OWNER_ID}</code>",
        f"• <b>Администраторов:</b> {len(admins)}\n",
    ]
    if admins:
        for idx, adm in enumerate(admins, start=1):
            tag = f" (@{adm.username})" if adm.username else ""
            lines.append(f"{idx}. 🛡 <b>{html.escape(adm.full_name)}</b>{html.escape(tag)} — <code>{adm.telegram_id}</code>")
    else:
        lines.append("<i>Администраторов пока нет. Нажмите кнопку ниже, чтобы добавить первого!</i>")

    return "\n".join(lines), admins


@router.message(Command("admins"), F.chat.type == ChatType.PRIVATE)
async def cmd_admins_list(message: Message, state: FSMContext):
    await state.clear()
    text, admins = await _render_admins_menu()
    await message.answer(text, reply_markup=owner_admins_kb(admins))


@router.callback_query(F.data == "own_admins")
async def cb_owner_admins(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    text, admins = await _render_admins_menu()
    try:
        await callback.message.edit_text(text, reply_markup=owner_admins_kb(admins))
    except Exception:
        await callback.message.answer(text, reply_markup=owner_admins_kb(admins))
    await callback.answer()


@router.callback_query(F.data == "own_add_admin")
async def cb_owner_add_admin_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(OwnerAdminFSM.waiting_target)
    await callback.message.edit_text(
        "➕ <b>Добавление администратора</b>\n\n"
        "Пришлите один из вариантов:\n"
        "1️⃣ <b>Перешлите любое сообщение</b> от нужного человека сюда\n"
        "2️⃣ Введите его <b>Telegram ID</b> (число, например <code>123456789</code>)\n"
        "3️⃣ Введите его <b>@username</b> (если он уже запускал бота)",
        reply_markup=cancel_fsm_kb(),
    )
    await callback.answer()


async def _resolve_and_grant_admin(
    message: Message,
    bot: Bot,
    raw_input: str | None = None,
) -> None:
    target_id: int | None = None
    target_username: str | None = None
    target_first: str | None = None
    target_full: str | None = None

    # Вариант 1: пересланное сообщение
    if message.forward_origin is not None:
        if isinstance(message.forward_origin, MessageOriginUser):
            u = message.forward_origin.sender_user
            target_id = u.id
            target_username = u.username
            target_first = u.first_name
            target_full = u.full_name
        else:
            await message.answer(
                "⚠️ У этого пользователя скрыт профиль при пересылке сообщений.\n"
                "Попросите его прислать свой Telegram ID (через @userinfobot) или ввести @username после запуска бота."
            )
            return
    else:
        token = (raw_input if raw_input is not None else (message.text or "")).strip()
        if token.isdigit():
            target_id = int(token)
        elif token.startswith("@") and len(token) > 1:
            uname = token.lstrip("@").lower()
            async with async_session_maker() as session:
                res = await session.execute(
                    select(User).where(User.username.ilike(uname))
                )
                found = res.scalar_one_or_none()
            if not found:
                await message.answer(
                    f"⚠️ Пользователь <b>{html.escape(token)}</b> не найден в базе.\n"
                    f"Попросите его сначала нажать /start в боте, либо введите его числовой Telegram ID."
                )
                return
            target_id = found.telegram_id
            target_username = found.username
            target_first = found.first_name
            target_full = found.full_name
        else:
            await message.answer(
                "⚠️ Не удалось распознать пользователя. Пришлите Telegram ID, @username или перешлите его сообщение."
            )
            return

    async with async_session_maker() as session:
        ok, msg = await role_registry.grant_admin(
            session,
            telegram_id=target_id,
            username=target_username,
            first_name=target_first,
            full_name=target_full,
        )

    if not ok:
        await message.answer(f"ℹ️ {msg}")
        return

    # Уведомляем нового админа и обновляем его клавиатуру
    try:
        await bot.send_message(
            chat_id=target_id,
            text=(
                "🛡 <b>Вам выданы права администратора!</b>\n\n"
                "В вашем меню появились кнопки «📊 Статистика» и «⚙️ Админ-панель»."
            ),
            reply_markup=main_menu_kb(target_id),
        )
    except Exception:
        pass

    text, admins = await _render_admins_menu()
    await message.answer(f"✅ {msg}\n\n{text}", reply_markup=owner_admins_kb(admins))


@router.message(OwnerAdminFSM.waiting_target)
async def fsm_owner_add_admin(message: Message, state: FSMContext, bot: Bot):
    await state.clear()
    await _resolve_and_grant_admin(message, bot)


@router.message(Command("addadmin"), F.chat.type == ChatType.PRIVATE)
async def cmd_add_admin(message: Message, command: CommandObject, bot: Bot):
    if not command.args:
        await message.answer("Использование: <code>/addadmin 123456789</code> или <code>/addadmin @username</code>")
        return
    await _resolve_and_grant_admin(message, bot, raw_input=command.args)


@router.callback_query(F.data.startswith("own_rem_admin:"))
async def cb_owner_remove_admin(callback: CallbackQuery, bot: Bot):
    target_id = int(callback.data.split(":")[1])
    async with async_session_maker() as session:
        ok, msg = await role_registry.revoke_admin(session, target_id)

    if not ok:
        await callback.answer(msg, show_alert=True)
        return

    try:
        await bot.send_message(
            chat_id=target_id,
            text="ℹ️ Ваши права администратора были сняты владельцем бота.",
            reply_markup=main_menu_kb(target_id),
        )
    except Exception:
        pass

    text, admins = await _render_admins_menu()
    await callback.message.edit_text(text, reply_markup=owner_admins_kb(admins))
    await callback.answer("Права сняты")


@router.message(Command("deladmin"), F.chat.type == ChatType.PRIVATE)
async def cmd_del_admin(message: Message, command: CommandObject, bot: Bot):
    if not command.args or not command.args.strip().isdigit():
        await message.answer("Использование: <code>/deladmin 123456789</code>")
        return
    target_id = int(command.args.strip())
    async with async_session_maker() as session:
        ok, msg = await role_registry.revoke_admin(session, target_id)
    if ok:
        try:
            await bot.send_message(
                chat_id=target_id,
                text="ℹ️ Ваши права администратора были сняты владельцем бота.",
                reply_markup=main_menu_kb(target_id),
            )
        except Exception:
            pass
    await message.answer(("✅ " if ok else "ℹ️ ") + msg)
