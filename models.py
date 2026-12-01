from datetime import datetime
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from config import get_now, DEFAULT_SEATS_LIMIT


class Base(DeclarativeBase):
    pass


class User(Base):
    """Пользователи бота с системой уровней (user / admin / owner)."""
    __tablename__ = "users"

    telegram_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, index=True)
    username: Mapped[str | None] = mapped_column(String(64), default=None, index=True)
    first_name: Mapped[str] = mapped_column(String(128), default="Зритель")
    full_name: Mapped[str] = mapped_column(String(256), default="Зритель")

    # Роли: "user" | "admin" | "owner"
    role: Mapped[str] = mapped_column(String(16), default="user", server_default="user", index=True)

    notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", index=True)
    registered_at: Mapped[datetime] = mapped_column(DateTime, default=get_now, server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=get_now, onupdate=get_now)

    bookings: Mapped[list["Booking"]] = relationship(back_populates="user")


class Show(Base):
    """Показ (сеанс) спектакля."""
    __tablename__ = "shows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    show_datetime: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    venue: Mapped[str] = mapped_column(String(255), default="Актовый зал", nullable=False)

    max_seats: Mapped[int] = mapped_column(Integer, default=DEFAULT_SEATS_LIMIT, nullable=False)
    photo_file_id: Mapped[str | None] = mapped_column(String(255), default=None, nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", index=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", index=True)

    created_by: Mapped[int | None] = mapped_column(BigInteger, default=None, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=get_now, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=get_now, onupdate=get_now)

    bookings: Mapped[list["Booking"]] = relationship(
        back_populates="show", cascade="all, delete-orphan"
    )


class Booking(Base):
    """Бронь зрителя на конкретный показ с уникальным кодом и статусом входа."""
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)

    show_id: Mapped[int] = mapped_column(
        ForeignKey("shows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False, index=True
    )

    guest_name: Mapped[str] = mapped_column(String(160), nullable=False)
    seats_count: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)

    # Статусы: "active" | "cancelled" | "checked_in"
    status: Mapped[str] = mapped_column(String(16), default="active", server_default="active", index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=get_now, server_default=func.now())
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, default=None, nullable=True)
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime, default=None, nullable=True)
    checked_in_by: Mapped[int | None] = mapped_column(BigInteger, default=None, nullable=True)

    # Флаги автоматических напоминаний (чтобы не слать повторно)
    reminded_24h: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    reminded_2h: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    show: Mapped["Show"] = relationship(back_populates="bookings")
    user: Mapped["User"] = relationship(back_populates="bookings")

    __table_args__ = (
        Index("idx_booking_show_status", "show_id", "status"),
        Index("idx_booking_user_status", "user_id", "status"),
    )
