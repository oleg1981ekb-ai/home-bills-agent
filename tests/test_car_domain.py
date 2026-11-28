"""Tests for Car Service Agent domain (models, anomaly, provider, FSM)."""

from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from home_bills_agent.domains.car.anomaly import can_detect_anomaly, is_mileage_anomaly
from home_bills_agent.domains.car.fsm import CarState
from home_bills_agent.domains.car.models import Base as CarBase
from home_bills_agent.domains.car.models import (
    CarProfile,
    MileageLog,
    ServiceBooking,
    ServiceEvent,
)
from home_bills_agent.providers.car_service import (
    BookingRequest,
    BookingResult,
    TelegramBookingProvider,
)


def _make_factory():
    engine = create_engine("sqlite://", future=True)
    CarBase.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def test_car_models_create():
    factory = _make_factory()
    with factory() as session:
        profile = CarProfile(
            user_id="u1",
            make="Toyota",
            model="Corolla",
            year=2020,
            vin="VIN123",
            license_plate="A123BC",
            service_interval_km=10000,
        )
        session.add(profile)
        session.commit()
        assert profile.id is not None

        log = MileageLog(
            user_id="u1",
            car_profile_id=profile.id,
            mileage=50000,
            source="text",
        )
        session.add(log)
        session.commit()
        assert log.id is not None

        booking = ServiceBooking(
            user_id="u1",
            car_profile_id=profile.id,
            service_type="ТО-1",
            scheduled_at=datetime(2026, 12, 1, 10, 0),
        )
        session.add(booking)
        session.commit()
        assert booking.id is not None

        ev = ServiceEvent(
            user_id="u1",
            car_profile_id=profile.id,
            event_type="booking.created",
            description="Создана запись",
        )
        session.add(ev)
        session.commit()
        assert ev.id is not None


def test_mileage_anomaly_detects_backwards():
    assert is_mileage_anomaly(40000, last_mileage=50000, recent=[]) is True


def test_mileage_anomaly_detects_jump():
    assert is_mileage_anomaly(80000, last_mileage=50000, recent=[], threshold_km=10000) is True


def test_mileage_anomaly_normal():
    assert is_mileage_anomaly(52000, last_mileage=50000, recent=[]) is False


def test_mileage_anomaly_first_registration():
    assert is_mileage_anomaly(50000, last_mileage=None, recent=[]) is True


def test_anomaly_detection_threshold():
    vals = [Decimal(50000), Decimal(52000), Decimal(51000)]
    assert can_detect_anomaly([int(v) for v in vals]) is True


def test_provider_dry_run():
    provider = TelegramBookingProvider(dry_run=True, auto_send=False)
    req = BookingRequest(
        user_id="u1",
        car_profile_id=1,
        service_type="ТО-1",
        estimated_cost=5000.0,
        scheduled_at=datetime(2026, 12, 1, 10, 0),
    )
    result = asyncio.run(provider.book(req))
    assert isinstance(result, BookingResult)
    assert result.ok is True
    assert result.dry_run is True


def test_provider_telegram():
    provider = TelegramBookingProvider(dry_run=False, auto_send=True)
    req = BookingRequest(
        user_id="u1",
        car_profile_id=1,
        service_type="ТО-1",
        estimated_cost=5000.0,
        scheduled_at=datetime(2026, 12, 1, 10, 0),
    )
    result = asyncio.run(provider.book(req))
    assert result.ok is True
    assert result.provider == "telegram"


def test_fsm_states_exist():
    assert CarState.WAITING_MILEAGE is not None
    assert CarState.ANOMALY_CHECK is not None
    assert CarState.BOOKING_CONFIRMED is not None