from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import OWNER_ID, INITIAL_ADMIN_IDS, logger, get_now
from models import User

ROLE_USER = "user"
ROLE_ADMIN = "admin"
ROLE_OWNER = "owner"

ROLE_LEVELS = {
    ROLE_USER: 0,
    ROLE_ADMIN: 1,
    ROLE_OWNER: 2,
}

ROLE_LABELS = {
    ROLE_USER: "Зритель",
    ROLE_ADMIN: "Администратор",
    ROLE_OWNER: "Владелец",
}


class RoleRegistry:
    """In-Memory реестр ролей (O(1) проверки в фильтрах и клавиатурах)."""

    def __init__(self) -> None:
        self._owners: set[int] = set()
        self._admins: set[int] = set()

    async def load(self, session: AsyncSession) -> None:
        self._owners.clear()
        self._admins.clear()

        if OWNER_ID:
            self._owners.add(OWNER_ID)
            owner = await session.get(User, OWNER_ID)
            if owner:
                if owner.role != ROLE_OWNER:
                    owner.role = ROLE_OWNER
            else:
                session.add(
                    User(
                        telegram_id=OWNER_ID,
                        first_name="Владелец",
                        full_name="Владелец",
                        role=ROLE_OWNER,
                    )
                )

        for aid in INITIAL_ADMIN_IDS:
            if aid == OWNER_ID:
                continue
            self._admins.add(aid)
            u = await session.get(User, aid)
            if u:
                if u.role == ROLE_USER:
                    u.role = ROLE_ADMIN
            else:
                session.add(
                    User(
                        telegram_id=aid,
                        first_name="Администратор",
                        full_name="Администратор",
                        role=ROLE_ADMIN,
                    )
                )

        await session.commit()

        res = await session.execute(
            select(User.telegram_id, User.role).where(User.role.in_([ROLE_ADMIN, ROLE_OWNER]))
        )
        for uid, role in res.all():
            if role == ROLE_OWNER:
                self._owners.add(uid)
            elif role == ROLE_ADMIN:
                self._admins.add(uid)

        logger.info(
            f"🔐 Роли загружены: владельцев={len(self._owners)}, админов={len(self._admins)}"
        )

    def get_role(self, user_id: int | None) -> str:
        if not user_id:
            return ROLE_USER
        if user_id == OWNER_ID or user_id in self._owners:
            return ROLE_OWNER
        if user_id in self._admins:
            return ROLE_ADMIN
        return ROLE_USER

    def get_level(self, user_id: int | None) -> int:
        return ROLE_LEVELS[self.get_role(user_id)]

    def is_owner(self, user_id: int | None) -> bool:
        return self.get_role(user_id) == ROLE_OWNER

    def is_admin(self, user_id: int | None) -> bool:
        return self.get_level(user_id) >= ROLE_LEVELS[ROLE_ADMIN]

    async def grant_admin(
        self,
        session: AsyncSession,
        telegram_id: int,
        username: str | None = None,
        first_name: str | None = None,
        full_name: str | None = None,
    ) -> tuple[bool, str]:
        if telegram_id == OWNER_ID or telegram_id in self._owners:
            return False, "Этот пользователь уже является владельцем бота."
        if telegram_id in self._admins:
            return False, "Этот пользователь уже имеет права администратора."

        user = await session.get(User, telegram_id)
        if user:
            user.role = ROLE_ADMIN
            if username:
                user.username = username.lstrip("@")
            if first_name:
                user.first_name = first_name
            if full_name:
                user.full_name = full_name
        else:
            user = User(
                telegram_id=telegram_id,
                username=username.lstrip("@") if username else None,
                first_name=first_name or "Администратор",
                full_name=full_name or first_name or "Администратор",
                role=ROLE_ADMIN,
                registered_at=get_now(),
                last_seen_at=get_now(),
            )
            session.add(user)

        await session.commit()
        self._admins.add(telegram_id)
        logger.info(f"👑 Назначен администратор: {telegram_id}")
        return True, "Права администратора успешно выданы."

    async def revoke_admin(self, session: AsyncSession, telegram_id: int) -> tuple[bool, str]:
        if telegram_id == OWNER_ID or telegram_id in self._owners:
            return False, "Нельзя снять права у владельца бота."
        if telegram_id not in self._admins:
            return False, "Этот пользователь не является администратором."

        user = await session.get(User, telegram_id)
        if user:
            user.role = ROLE_USER
            await session.commit()

        self._admins.discard(telegram_id)
        logger.info(f"🔽 Сняты права администратора: {telegram_id}")
        return True, "Права администратора сняты."

    async def list_admins(self, session: AsyncSession) -> list[User]:
        res = await session.execute(
            select(User)
            .where(User.role == ROLE_ADMIN)
            .order_by(User.registered_at.asc())
        )
        return list(res.scalars().all())


role_registry = RoleRegistry()
