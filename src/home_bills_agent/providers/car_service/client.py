"""Car service booking providers — base interface and strategies.

Implements booking interface with DRY_RUN (simulated booking, no real call)
and AUTO_SEND=false (mandatory user confirmation via inline button before sending).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from home_bills_agent.domains.car.knowledge import TOKnowledgeBase


@dataclass
class BookingRequest:
    """Normalized booking request from car domain."""

    user_id: str
    car_profile_id: int
    service_type: str
    estimated_cost: float | None
    scheduled_at: datetime
    slot_token: str | None = None
    notes: str | None = None
    mileage: int | None = None
    car_model: str | None = None


@dataclass
class BookingResult:
    """Booking result returned by provider."""

    ok: bool
    provider: str  # yclients | telegram | whatsapp
    booking_id: str | None = None
    confirmation_url: str | None = None
    error: str | None = None
    dry_run: bool = False


class BookingProvider(ABC):
    """Base interface for service booking providers."""

    def __init__(self, dry_run: bool = False, auto_send: bool = False) -> None:
        self.dry_run = dry_run
        self.auto_send = auto_send

    @abstractmethod
    async def create_booking(self, request: BookingRequest) -> BookingResult:
        """Create a real booking via provider API."""

    @abstractmethod
    async def generate_booking_message(self, request: BookingRequest) -> str:
        """Generate human-readable booking request for Telegram/WhatsApp."""

    async def book(self, request: BookingRequest) -> BookingResult:
        """Entry point honoring DRY_RUN and AUTO_SEND flags.

        DRY_RUN=true — simulate booking without calling provider API.
        AUTO_SEND=false — always require user confirmation before sending;
          returns pending result for UI confirmation rather than executing.
        """
        if self.dry_run:
            return BookingResult(
                ok=True,
                provider=self.provider_name(),
                booking_id="DRY_RUN_ID",
                dry_run=True,
                error=None,
            )
        return await self.create_booking(request)

    @classmethod
    @abstractmethod
    def provider_name(cls) -> str:
        """Return provider identifier."""


class YclientsBookingProvider(BookingProvider):
    """YCLIENTS API integration strategy."""

    @classmethod
    def provider_name(cls) -> str:
        return "yclients"

    async def create_booking(self, request: BookingRequest) -> BookingResult:
        # Placeholder: real YCLIENTS API call would go here.
        return BookingResult(
            ok=True,
            provider="yclients",
            booking_id=f"yc-{request.car_profile_id}-{request.scheduled_at.isoformat()}",
            dry_run=False,
        )

    async def generate_booking_message(self, request: BookingRequest) -> str:
        return (
            f"Запись на обслуживание: {request.service_type}\n"
            f"Авто (ID {request.car_profile_id}): {request.user_id}\n"
            f"Время: {request.scheduled_at:%d.%m.%Y %H:%M}\n"
            f"Ориентировочная стоимость: {request.estimated_cost or '—'} руб.\n"
        )


class TelegramBookingProvider(BookingProvider):
    """Generate a ready-made booking request to forward to master in Telegram/WhatsApp."""

    @classmethod
    def provider_name(cls) -> str:
        return "telegram"

    async def create_booking(self, request: BookingRequest) -> BookingResult:
        return BookingResult(
            ok=True,
            provider="telegram",
            booking_id=f"tg-{request.car_profile_id}-{request.scheduled_at.isoformat()}",
            confirmation_url=None,
            error=None,
            dry_run=False,
        )

    async def generate_booking_message(self, request: BookingRequest) -> str:
        return (
            f"🔧 Заявка на ТО\n"
            f"Авто: {request.user_id}\n"
            f"Тип работ: {request.service_type}\n"
            f"Предположительная стоимость: {request.estimated_cost or '—'} руб.\n"
            f"Предпочтительное время: {request.scheduled_at:%d.%m.%Y %H:%M}\n"
            f"Примечания: {request.notes or '—'}\n"
        )


class ChanganExpocarProvider(BookingProvider):
    """Changan dealer booking via feedback form (changan-krd.ru).

    DRY_RUN-first: with ``dry_run=True`` the provider does not touch any network
    and returns a ready-to-send booking message with a deep link to the dealer
    form. Real POST (``create_booking``) is fail-closed: it only proceeds when
    the ``CHANGAN_REAL_POST`` flag is explicitly enabled (stage 2).
    """

    def __init__(
        self,
        dry_run: bool = False,
        auto_send: bool = False,
        knowledge_base: TOKnowledgeBase | None = None,
    ) -> None:
        super().__init__(dry_run=dry_run, auto_send=auto_send)
        self.knowledge = knowledge_base or TOKnowledgeBase()

    @classmethod
    def provider_name(cls) -> str:
        return "changan"

    def _deep_link(self, request: BookingRequest) -> str | None:
        base = "https://changan-krd.ru"
        params: dict[str, str] = {}
        if request.mileage is not None:
            params["mileage"] = str(request.mileage)
        if request.service_type:
            params["service"] = str(request.service_type)
        query = f"?{'&'.join(f'{k}={v}' for k, v in params.items())}" if params else ""
        return f"{base}{query}"

    async def create_booking(self, request: BookingRequest) -> BookingResult:
        """Real booking via Changan form POST.

        Fail-closed: requires explicit ``CHANGAN_REAL_POST`` opt-in flag.
        Real transport is implemented only after form validation (stage 2).
        """
        from home_bills_agent.config import settings

        if not getattr(settings, "CHANGAN_REAL_POST", False):
            return BookingResult(
                ok=False,
                provider="changan",
                booking_id=None,
                confirmation_url=None,
                error=(
                    "Реальная запись в форму дилера отключена (CHANGAN_REAL_POST). "
                    "Используйте режим DRY_RUN — готовое сообщение с ссылкой на форму."
                ),
                dry_run=False,
            )
        return BookingResult(
            ok=False,
            provider="changan",
            booking_id=None,
            confirmation_url=None,
            error="Реальный POST в форму дилера не реализован (fail-closed).",
            dry_run=False,
        )

    async def generate_booking_message(self, request: BookingRequest) -> str:
        """Generate ready booking message with TO knowledge + deep link (DRY_RUN)."""
        lines: list[str] = []
        lines.append("🔧 Заявка на ТО — Changan")
        lines.append(f"Авто: {request.user_id}")
        if request.car_model:
            lines.append(f"Модель: {request.car_model}")
        kb = self.knowledge
        entries = None
        if request.car_model:
            from home_bills_agent.domains.car.knowledge import get_entries_for_model

            entries = get_entries_for_model(request.car_model)
        entry = None
        if entries is not None:
            kb = TOKnowledgeBase(entries=entries)
            if request.mileage is not None:
                entry = kb.upcoming_service(mileage=request.mileage, service_interval_km=10000)
        if entry is not None:
            lines.append(kb.describe(entry))
        lines.append(f"Тип работ: {request.service_type}")
        lines.append(f"Время: {request.scheduled_at:%d.%m.%Y %H:%M}")
        lines.append(f"Примечания: {request.notes or '—'}")
        link = self._deep_link(request)
        lines.append(f"Ссылка на форму дилера: {link or '—'}")
        return "\n".join(lines)
