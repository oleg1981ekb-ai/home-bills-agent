"""Car Service Agent models (SQLAlchemy).

Tables:
- car_profiles — vehicle profile (make, model, year, VIN, license_plate, service_interval_km)
- mileage_logs — mileage history entries
- service_bookings — service appointment records
- service_events — event log for car domain (separate from billing events)
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all car domain models."""


class CarProfile(Base):
    """Vehicle profile for a user."""

    __tablename__ = "car_profiles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True, nullable=False, unique=True)

    make = Column(String, nullable=False)
    model = Column(String, nullable=False)
    year = Column(Integer, nullable=False)
    vin = Column(String, nullable=True, unique=True)
    license_plate = Column(String, nullable=True, unique=True)

    service_interval_km = Column(Integer, nullable=False, default=10000)
    last_service_mileage = Column(Integer, nullable=True)
    last_service_date = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    def __repr__(self) -> str:
        return (
            f"<CarProfile(user_id={self.user_id!r}, "
            f"{self.make} {self.model} {self.year}, "
            f"plate={self.license_plate!r})>"
        )


class MileageLog(Base):
    """Mileage reading entry."""

    __tablename__ = "mileage_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True, nullable=False)
    car_profile_id = Column(Integer, index=True, nullable=False)

    mileage = Column(Integer, nullable=False)
    recorded_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    source = Column(String, nullable=False, default="text")  # text | photo
    is_anomaly = Column(Integer, default=0, nullable=False)  # 1 = flagged

    def __repr__(self) -> str:
        return (
            f"<MileageLog(user_id={self.user_id!r}, "
            f"mileage={self.mileage}, anomaly={bool(self.is_anomaly)})>"
        )


class ServiceBooking(Base):
    """Service appointment booking."""

    __tablename__ = "service_bookings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True, nullable=False)
    car_profile_id = Column(Integer, index=True, nullable=False)

    service_type = Column(String, nullable=False)  # e.g., "ТО-1", "ТО-2", "oil_change"
    estimated_cost = Column(Numeric(10, 2), nullable=True)
    scheduled_at = Column(DateTime, nullable=False)
    slot_token = Column(String, nullable=True)  # provider-specific slot identifier

    status = Column(String, index=True, nullable=False, default="PENDING")  # PENDING | CONFIRMED | CANCELLED | COMPLETED
    provider = Column(String, nullable=True)  # yclients | telegram | whatsapp
    provider_booking_id = Column(String, nullable=True)
    notes = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
    confirmed_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)

    def __repr__(self) -> str:
        return (
            f"<ServiceBooking(user_id={self.user_id!r}, "
            f"type={self.service_type!r}, at={self.scheduled_at}, "
            f"status={self.status!r})>"
        )


class ServiceEvent(Base):
    """Event log for car domain (separate from billing events)."""

    __tablename__ = "service_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True, nullable=False)
    car_profile_id = Column(Integer, index=True, nullable=True)

    event_type = Column(String, index=True, nullable=False)
    description = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self) -> str:
        return (
            f"<ServiceEvent(user_id={self.user_id!r}, "
            f"type={self.event_type!r}, at={self.created_at})>"
        )