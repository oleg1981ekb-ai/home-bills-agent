"""Car Service Agent Telegram handlers — professional UX edition.

Isolated domain router for /car command and service booking flow.
Runs in parallel with water router via dp.include_router(car_router) ordered
before water router so numeric mileage inputs are routed here first.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from home_bills_agent.config import settings
from home_bills_agent.domains.car.anomaly import is_mileage_anomaly
from home_bills_agent.domains.car.fsm import CarState
from home_bills_agent.providers.car_service import (
    BookingRequest,
    ChanganExpocarProvider,
    TelegramBookingProvider,
    YclientsBookingProvider,
)

router = Router()

SERVICE_TYPES = [
    ("ТО-1", "oil_change"),
    ("ТО-2", "inspection"),
    ("Замена масла", "oil_change"),
    ("Диагностика", "diagnostics"),
]

CAR_MENU_KB = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="📏 Ввести пробег", callback_data="car:mileage")],
        [InlineKeyboardButton(text="🔧 Записаться на ТО", callback_data="car:book")],
        [InlineKeyboardButton(text="ℹ️ Профиль авто", callback_data="car:profile")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="car:main")],
    ]
)

BACK_TO_MENU_KB = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="↩️ Назад в меню", callback_data="car:menu")]
    ]
)


def _menu_kb() -> InlineKeyboardMarkup:
    return CAR_MENU_KB


def _back_kb(target: str = "car:menu") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="↩️ Назад", callback_data=target)]
        ]
    )


def _service_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=label, callback_data=f"car:service:{key}")]
        for label, key in SERVICE_TYPES
    ]
    rows.append([InlineKeyboardButton(text="↩️ Назад в меню", callback_data="car:menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _slot_kb() -> InlineKeyboardMarkup:
    slots = [
        ("Завтра 10:00", "2026-11-29T10:00"),
        ("Завтра 14:00", "2026-11-29T14:00"),
        ("Послезавтра 10:00", "2026-11-30T10:00"),
        ("Послезавтра 14:00", "2026-11-30T14:00"),
    ]
    rows = [
        [InlineKeyboardButton(text=label, callback_data=f"car:slot:{iso}")]
        for label, iso in slots
    ]
    rows.append([InlineKeyboardButton(text="↩️ Назад к выбору работ", callback_data="car:book")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _booking_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Подтвердить запись", callback_data="car:booking:confirm"),
                InlineKeyboardButton(text="❌ Отменить", callback_data="car:menu"),
            ]
        ]
    )


def _anomaly_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Подтвердить пробег", callback_data="car:mileage:confirm"),
                InlineKeyboardButton(text="✏️ Ввести заново", callback_data="car:mileage"),
            ],
            [InlineKeyboardButton(text="↩️ Назад в меню", callback_data="car:menu")],
        ]
    )


@router.message(F.text == "/car")
async def cmd_car(message: Message, state: FSMContext) -> None:
    """Open Car Service Agent menu."""
    await state.clear()
    await message.answer(
        "🚗 Агент контроля пробега и записи на ТО\n\n"
        "Выберите действие:",
        reply_markup=_menu_kb(),
    )


@router.callback_query(F.data == "car:main")
@router.callback_query(F.data == "car:menu")
async def cb_car_menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.message.edit_text(
        "🚗 Агент контроля пробега и записи на ТО\n\n"
        "Выберите действие:",
        reply_markup=_menu_kb(),
    )
    await callback.answer()


@router.callback_query(F.data == "car:mileage")
async def cb_car_mileage(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CarState.WAITING_MILEAGE)
    await callback.message.edit_text(
        "📏 Введите текущий пробег (км):\n\n"
        "Например: 45230",
        reply_markup=_back_kb("car:menu"),
    )
    await callback.answer()


@router.message(F.text.regexp(r"^\d+$"), CarState.WAITING_MILEAGE)
async def msg_car_mileage(message: Message, state: FSMContext) -> None:
    mileage = int(message.text.strip())

    state_data = await state.get_data()
    last_mileage = state_data.get("last_mileage")
    recent = state_data.get("recent_mileage", [])
    threshold = int(getattr(settings, "CAR_SERVICE_REMIND_BEFORE_KM", 10000))

    anomaly = is_mileage_anomaly(mileage, last_mileage, recent, threshold_km=threshold)

    if anomaly:
        await state.update_data(
            pending_mileage=mileage,
            last_mileage=last_mileage,
            recent_mileage=recent,
        )
        await state.set_state(CarState.ANOMALY_CHECK)
        last = last_mileage if last_mileage else "неизвестен"
        await message.answer(
            f"⚠️ Пробег {mileage} км вызывает подозрение.\n"
            f"Предыдущий: {last} км.\n"
            f"Порог скачка: {threshold} км.\n\n"
            f"Подтвердите ввод:",
            reply_markup=_anomaly_kb(),
        )
        return

    await _save_mileage(message, state, mileage)


@router.message(CarState.WAITING_MILEAGE)
async def msg_car_mileage_invalid(message: Message) -> None:
    """Handle non-numeric input while waiting for mileage."""
    await message.answer(
        "❌ Пожалуйста, введите число (пробег в км), например: 45230",
        reply_markup=_back_kb("car:menu"),
    )


@router.callback_query(F.data == "car:mileage:confirm", CarState.ANOMALY_CHECK)
async def cb_car_mileage_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    mileage = data.get("pending_mileage")
    if mileage is None:
        await callback.answer("❌ Нет сохранённого пробега.")
        return
    await _save_mileage(callback.message, state, mileage, is_callback=True)
    await callback.answer("✅ Пробег подтверждён и сохранён.")


async def _save_mileage(message_or_cb: Any, state: FSMContext, mileage: int, is_callback: bool = False) -> None:
    data = await state.get_data()
    recent = data.get("recent_mileage", [])
    recent.append(mileage)
    if len(recent) > 6:
        recent = recent[-6:]
    await state.update_data(last_mileage=mileage, recent_mileage=recent)

    text = f"✅ Пробег {mileage} км сохранён."
    kb = BACK_TO_MENU_KB

    if is_callback:
        await message_or_cb.edit_text(text, reply_markup=kb)
    else:
        await message_or_cb.answer(text, reply_markup=kb)


@router.callback_query(F.data == "car:book")
async def cb_car_book(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CarState.CHOOSING_SERVICE)
    await callback.message.edit_text(
        "🔧 Запись на ТО — Этап 1 из 3\n\n"
        "Выберите тип работ:",
        reply_markup=_service_kb(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("car:service:"), CarState.CHOOSING_SERVICE)
async def cb_car_service(callback: CallbackQuery, state: FSMContext) -> None:
    key = callback.data.split(":", 2)[2]
    label = next((l for l, k in SERVICE_TYPES if k == key), key)
    await state.update_data(service_type=label, service_key=key)
    await state.set_state(CarState.CHOOSING_SLOT)
    await callback.message.edit_text(
        f"🔧 Запись на ТО — Этап 2 из 3\n\n"
        f"Тип работ: {label}\n\n"
        f"Выберите предпочтительное время:",
        reply_markup=_slot_kb(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("car:slot:"), CarState.CHOOSING_SLOT)
async def cb_car_slot(callback: CallbackQuery, state: FSMContext) -> None:
    iso = callback.data.split(":", 2)[2]
    await state.update_data(scheduled_at=iso)
    await state.set_state(CarState.CONFIRM_BOOKING)
    data = await state.get_data()
    await callback.message.edit_text(
        f"🔧 Запись на ТО — Этап 3 из 3\n\n"
        f"Тип работ: {data['service_type']}\n"
        f"Время: {iso[:10]} {iso[11:16]}\n\n"
        f"Подтвердить запись?",
        reply_markup=_booking_confirm_kb(),
    )
    await callback.answer()


@router.callback_query(F.data == "car:booking:confirm", CarState.CONFIRM_BOOKING)
async def cb_car_booking_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    provider_cls = (
        YclientsBookingProvider
        if getattr(settings, "CAR_BOOKING_PROVIDER", "telegram") == "yclients"
        else TelegramBookingProvider
    )
    if getattr(settings, "CAR_BOOKING_PROVIDER", "telegram") == "changan":
        provider = ChanganExpocarProvider(
            dry_run=getattr(settings, "CAR_DRY_RUN", settings.DRY_RUN),
            auto_send=getattr(settings, "CAR_AUTO_SEND", settings.AUTO_SEND),
            knowledge_base=data.get("knowledge_base"),
        )
    else:
        provider = provider_cls(
            dry_run=getattr(settings, "CAR_DRY_RUN", settings.DRY_RUN),
            auto_send=getattr(settings, "CAR_AUTO_SEND", settings.AUTO_SEND),
        )

    scheduled_at = datetime.fromisoformat(data["scheduled_at"])
    # Pull mileage from FSM state (set during mileage input)
    state_data = await state.get_data()
    mileage = state_data.get("last_mileage")
    request = BookingRequest(
        user_id=str(callback.from_user.id),
        car_profile_id=1,  # placeholder until car profile registration
        service_type=data["service_type"],
        estimated_cost=None,
        scheduled_at=scheduled_at,
        slot_token=data.get("slot_token"),
        mileage=mileage,
        car_model=data.get("car_model"),
    )

    result = await provider.book(request)
    if result.ok:
        await state.set_state(CarState.BOOKING_CONFIRMED)
        text = (
            f"✅ Запись оформлена (провайдер: {result.provider}).\n"
            f"Тип работ: {request.service_type}\n"
            f"Время: {request.scheduled_at:%d.%m.%Y %H:%M}\n"
        )
        if result.dry_run:
            text += "\n🧪 Режим DRY_RUN — реальная отправка не выполнялась.\n"
            text += "Для реальной записи отключите CAR_DRY_RUN в настройках."
        # Append Changan-specific ready message & deep link
        if isinstance(provider, ChanganExpocarProvider):
            text += "\n\n" + await provider.generate_booking_message(request)
        kb = BACK_TO_MENU_KB
    else:
        text = (
            f"❌ Ошибка записи: {result.error or 'неизвестная ошибка'}\n\n"
            f"Попробуйте ещё раз или обратитесь позже."
        )
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔄 Повторить запись", callback_data="car:book")],
                [InlineKeyboardButton(text="↩️ Назад в меню", callback_data="car:menu")],
            ]
        )

    await callback.message.edit_text(text, reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data == "car:profile")
async def cb_car_profile(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CarState.MILEAGE_CONFIRMED)  # reuse as profile root
    await callback.message.edit_text(
        "ℹ️ Профиль авто\n\n"
        "Зарегистрируйте ваш автомобиль:\n"
        "1. Марка и модель\n"
        "2. Год выпуска\n"
        "3. VIN\n"
        "4. Госномер\n"
        "5. Интервал ТО (км)\n\n"
        "Начните с ввода марки и модели:",
        reply_markup=_back_kb("car:menu"),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("car:"))
async def cb_car_unknown(callback: CallbackQuery) -> None:
    await callback.answer("Функция в разработке.")
