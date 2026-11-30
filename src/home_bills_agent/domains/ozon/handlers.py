"""Ozon domain Telegram handlers (ADR-0008).

Review draft composition flow (MVP):
- /ozon or "📦 Озон" opens the Ozon menu.
- "✍️ Составить отзыв" → confirm receipt → daily-limit check.
- Guided steps: product name → rating 1–5 → likes/dislikes → tone.
- Final screen: draft text + [Скопировать] [Открыть Озон] [Перегенерировать] [Отмена].

No publication ever happens: the result is a draft (DRY_RUN-first).
"""

from __future__ import annotations

import logging
from datetime import date, datetime

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from home_bills_agent.assistant.llm_client import PROVIDERS, available_providers
from home_bills_agent.assistant.review_writer import ReviewDraft, ReviewFacts
from home_bills_agent.config import settings
from home_bills_agent.domains.ozon.fsm import OzonState
from home_bills_agent.domains.ozon.knowledge import allowed_tones, is_within_daily_limit
from home_bills_agent.domains.ozon.models import Base as OzonBase
from home_bills_agent.domains.ozon.models import OzonEvent, OzonReviewDraft
from home_bills_agent.domains.ozon.preferences import provider_keyboard, set_user_pref
from home_bills_agent.providers.ozon import OzonApiProvider, OzonDryRunProvider, OzonProvider
from home_bills_agent.storage.db import DEFAULT_DB_PATH

router = Router()
logger = logging.getLogger(__name__)

_session_factory: sessionmaker | None = None


def _get_session_factory() -> sessionmaker:
    """Lazily create the Ozon DB session factory (same SQLite file)."""
    global _session_factory
    if _session_factory is None:
        path = str(DEFAULT_DB_PATH)
        engine = create_engine(f"sqlite:///{path}", echo=False, future=True)
        OzonBase.metadata.create_all(engine)
        _session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    return _session_factory


def _reset_session_factory_for_tests(factory: sessionmaker | None) -> None:
    """Allow tests to inject an isolated session factory."""
    global _session_factory
    _session_factory = factory


def _daily_draft_count(user_id: str) -> int:
    """Count drafts the user created today."""
    try:
        sf = _get_session_factory()
        start = datetime.combine(date.today(), datetime.min.time())
        with sf() as session:
            return (
                session.query(OzonReviewDraft)
                .filter(OzonReviewDraft.user_id == user_id)
                .filter(OzonReviewDraft.created_at >= start)
                .count()
            )
    except Exception as e:  # noqa: BLE001
        logger.warning("Failed to count daily drafts: %s", e)
        return 0


def _save_draft(user_id: str, draft: ReviewDraft, facts: ReviewFacts) -> None:
    """Persist a review draft and journal an event."""
    try:
        sf = _get_session_factory()
        with sf() as session:
            session.add(
                OzonReviewDraft(
                    user_id=user_id,
                    product_name=facts.product_name,
                    rating=draft.rating,
                    tone=draft.tone,
                    draft_text=draft.text,
                    status="DRAFT",
                    provider=draft.provider,
                )
            )
            session.add(
                OzonEvent(
                    user_id=user_id,
                    event_type="review.drafted",
                    description=(
                        f"Черновик отзыва: {facts.product_name}, "
                        f"оценка {draft.rating}, тон {draft.tone}"
                    ),
                )
            )
            session.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("Failed to persist Ozon draft: %s", e)


# ── Keyboards ──
def _ozon_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✍️ Составить отзыв", callback_data="ozon:review:start")],
            [InlineKeyboardButton(text="🏠 Выбор домена", callback_data="domain:select")],
        ]
    )


def _receipt_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Получил и пользовался", callback_data="ozon:receipt:yes"),
                InlineKeyboardButton(text="❌ Не получил", callback_data="ozon:receipt:no"),
            ]
        ]
    )


def _rating_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⭐⭐⭐⭐⭐", callback_data="ozon:rating:5"),
                InlineKeyboardButton(text="⭐⭐⭐⭐", callback_data="ozon:rating:4"),
                InlineKeyboardButton(text="⭐⭐⭐", callback_data="ozon:rating:3"),
            ],
            [
                InlineKeyboardButton(text="⭐⭐", callback_data="ozon:rating:2"),
                InlineKeyboardButton(text="⭐", callback_data="ozon:rating:1"),
            ],
        ]
    )


def _likes_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✍️ Пропустить", callback_data="ozon:likes:skip")],
        ]
    )


def _tone_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="Кратко", callback_data="ozon:tone:short")],
        [InlineKeyboardButton(text="Нейтрально", callback_data="ozon:tone:neutral")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _result_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📋 Скопировать", callback_data="ozon:result:copy"),
                InlineKeyboardButton(text="🔗 Открыть Озон", callback_data="ozon:result:open"),
            ],
            [
                InlineKeyboardButton(text="♻️ Перегенерировать", callback_data="ozon:result:regenerate"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="ozon:result:cancel"),
            ],
        ]
    )


def _draft_error_kb(failed_provider: str | None) -> InlineKeyboardMarkup:
    """Error-recovery keyboard (ADR-0010 Stage 5)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Повторить", callback_data="ozon:error:retry"
                ),
                InlineKeyboardButton(
                    text="Другой провайдер", callback_data="ozon:error:other"
                ),
            ],
            [
                InlineKeyboardButton(text="📄 Шаблон", callback_data="ozon:error:template"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="ozon:error:cancel"),
            ],
        ]
    )


# ── Entry points ──
@router.message(F.text == "/ozon")
async def cmd_ozon(message: Message, state: FSMContext) -> None:
    """Open the Ozon menu."""
    await state.clear()
    await message.answer(
        "📦 Домен: Озон — Покупки с умом\n\nВыберите действие:",
        reply_markup=_ozon_menu_kb(),
    )


@router.callback_query(F.data == "domain:ozon")
async def cb_domain_ozon(callback: CallbackQuery, state: FSMContext) -> None:
    """Switch to the Ozon domain from the domain selector."""
    await state.clear()
    await callback.answer()
    await callback.message.edit_text(
        "📦 Домен: Озон — Покупки с умом\n\nВыберите действие:",
        reply_markup=_ozon_menu_kb(),
    )


@router.callback_query(F.data == "ozon:main")
async def cb_ozon_main(callback: CallbackQuery, state: FSMContext) -> None:
    """Show the Ozon menu."""
    await state.clear()
    await callback.answer()
    await callback.message.edit_text(
        "📦 Домен: Озон — Покупки с умом\n\nВыберите действие:",
        reply_markup=_ozon_menu_kb(),
    )


@router.callback_query(F.data == "ozon:review:start")
async def cb_ozon_review_start(callback: CallbackQuery, state: FSMContext) -> None:
    """Start review composition: enforce daily limit, then ask receipt confirmation."""
    user_id = str(callback.from_user.id)
    limit = int(getattr(settings, "OZON_REVIEW_DAILY_LIMIT", 3))
    if not is_within_daily_limit(_daily_draft_count(user_id), limit):
        await callback.answer("Лимит достигнут", show_alert=True)
        await callback.message.edit_text(
            f"⚠️ Лимит черновиков отзывов в день достигнут ({limit} шт.).\n"
            "Попробуйте завтра.",
            reply_markup=_ozon_menu_kb(),
        )
        return
    await callback.answer()
    await callback.message.edit_text(
        "Пожалуйста, подтвердите, что вы получили товар и пользовались им:",
        reply_markup=_receipt_kb(),
    )


@router.callback_query(F.data == "ozon:receipt:yes")
async def cb_ozon_receipt_yes(callback: CallbackQuery, state: FSMContext) -> None:
    """Receipt confirmed — show provider selection (ADR-0010)."""
    user_id = str(callback.from_user.id)
    await state.set_state(OzonState.PROVIDER_SELECT)
    await callback.answer("✅ Подтверждено")
    await callback.message.edit_text(
        "🤖 Выберите модель для отзыва:",
        reply_markup=provider_keyboard(user_id),
    )


@router.callback_query(F.data == "ozon:receipt:no")
async def cb_ozon_receipt_no(callback: CallbackQuery, state: FSMContext) -> None:
    """User has not received the item — drafting disallowed."""
    await state.clear()
    await callback.answer()
    await callback.message.edit_text(
        "Составление отзыва доступно только после получения товара.\n/ozon — вернуться в меню.",
        reply_markup=_ozon_menu_kb(),
    )


# ── Provider selection (ADR-0010) ──
@router.callback_query(F.data.startswith("ozon:provider:"), OzonState.PROVIDER_SELECT)
async def cb_ozon_provider(callback: CallbackQuery, state: FSMContext) -> None:
    """Handle provider selection."""
    user_id = str(callback.from_user.id)
    provider = callback.data.split(":", 2)[2]

    if provider == "back":
        # Back to receipt confirmation
        await state.clear()
        await callback.answer()
        await callback.message.edit_text(
            "Пожалуйста, подтвердите, что вы получили товар и пользовались им:",
            reply_markup=_receipt_kb(),
        )
        return

    # Validate provider is available
    avail = available_providers()
    if provider not in avail:
        await callback.answer("Модель недоступна, выберите другую", show_alert=True)
        return

    # Persist preference
    set_user_pref(user_id, provider)

    await state.update_data(selected_provider=provider)
    await state.set_state(OzonState.COMPOSING_REVIEW)
    await state.update_data(step=1)
    await callback.answer(f"Выбрано: {PROVIDERS[provider]['label']}")

    await callback.message.edit_text(
        "Шаг 1 из 4. Введите название товара:",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="🏠 Выбор домена", callback_data="domain:select")]]
        ),
    )


# ── Step input (text) ──
@router.message(OzonState.COMPOSING_REVIEW)
async def msg_ozon_composing(message: Message, state: FSMContext) -> None:
    """Handle text steps in the composition flow (product name, likes/dislikes)."""
    data = await state.get_data()
    step = int(data.get("step", 1))
    text = (message.text or "").strip()

    if step == 1:
        if not text:
            await message.answer("Введите название товара текстом.")
            return
        await state.update_data(product_name=text, step=2)
        await message.answer("Шаг 2 из 4. Оцените товар (1–5):", reply_markup=_rating_kb())
    elif step == 2:
        # Allow manual numeric rating entry as a fallback to the buttons.
        if text.isdigit() and 1 <= int(text) <= 5:
            await state.update_data(rating=int(text), step=3)
            await message.answer(
                "Шаг 3 из 4. Что понравилось / что не понравилось? "
                "Можно кратко, необязательно.",
                reply_markup=_likes_kb(),
            )
        else:
            await message.answer("Выберите оценку кнопками ниже (1–5).", reply_markup=_rating_kb())
    elif step == 3:
        await state.update_data(likes=text, step=4)
        await message.answer("Шаг 4 из 4. Выберите тон отзыва:", reply_markup=_tone_kb())


# ── Rating callback ──
@router.callback_query(F.data.startswith("ozon:rating:"), OzonState.COMPOSING_REVIEW)
async def cb_ozon_rating(callback: CallbackQuery, state: FSMContext) -> None:
    value = callback.data.split(":", 2)[2]
    if not value.isdigit():
        await callback.answer("Выберите оценку 1–5.")
        return
    await state.update_data(rating=int(value), step=3)
    await callback.answer()
    await callback.message.edit_text(
        "Шаг 3 из 4. Что понравилось / что не понравилось? Можно кратко, необязательно.",
        reply_markup=_likes_kb(),
    )


# ── Likes skip ──
@router.callback_query(F.data == "ozon:likes:skip", OzonState.COMPOSING_REVIEW)
async def cb_ozon_likes_skip(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(likes="", step=4)
    await callback.answer()
    await callback.message.edit_text("Шаг 4 из 4. Выберите тон отзыва:", reply_markup=_tone_kb())


# ── Tone callback → generate ──
@router.callback_query(F.data.startswith("ozon:tone:"), OzonState.COMPOSING_REVIEW)
async def cb_ozon_tone(callback: CallbackQuery, state: FSMContext) -> None:
    tone = callback.data.split(":", 2)[2]
    if tone not in allowed_tones():
        tone = "short"
    await state.update_data(tone=tone)
    await callback.answer("✍️ Составляю черновик...")
    await _generate_draft(callback, state)


async def _generate_draft(event: CallbackQuery, state: FSMContext) -> None:
    """Compose the draft via provider, persist it, show the REVIEW_READY screen."""
    data = await state.get_data()
    facts = ReviewFacts(
        product_name=str(data.get("product_name", "товар")),
        rating=int(data.get("rating", 5)),
        likes=str(data.get("likes", "")),
        tone=str(data.get("tone", "short")),
    )

    llm_provider = data.get("selected_provider")
    if not llm_provider:
        # Fall back to user preference or global default
        from home_bills_agent.domains.ozon.preferences import get_user_pref
        llm_provider = get_user_pref(str(event.from_user.id))

    provider: OzonProvider
    if getattr(settings, "OZON_PROVIDER", "dryrun") == "api":
        provider = OzonApiProvider()
    else:
        provider = OzonDryRunProvider()

    draft = await provider.compose_review_draft(facts, llm_provider=llm_provider)
    if not draft.ok:
        # Stage 5 (ADR-0010): named error + retry/other/template buttons.
        prov_name = llm_provider.upper() if llm_provider else "Unknown"
        await event.message.answer(
            f"❌ {prov_name}: {draft.error or 'неизвестная ошибка'}\n"
            "Черновик не публикуется.",
            reply_markup=_draft_error_kb(llm_provider),
        )
        return

    _save_draft(str(event.from_user.id), draft, facts)
    await state.update_data(draft_text=draft.text)
    await state.set_state(OzonState.REVIEW_READY)

    await event.message.answer(
        f"✍️ Черновик отзыва (тон: {draft.tone}, оценка: {draft.rating}/5):\n\n"
        f"{draft.text}\n\n"
        "ℹ️ Публикация не выполняется автоматически — это черновик.",
        reply_markup=_result_kb(),
    )


# ── REVIEW_READY actions ──
@router.callback_query(F.data == "ozon:result:copy", OzonState.REVIEW_READY)
async def cb_ozon_result_copy(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    draft_text = str(data.get("draft_text", ""))
    await callback.answer("Текст отправлен отдельным сообщением для копирования.")
    if draft_text:
        await callback.message.answer(f"📋 Скопируйте текст:\n\n{draft_text}")


@router.callback_query(F.data == "ozon:result:open", OzonState.REVIEW_READY)
async def cb_ozon_result_open(callback: CallbackQuery) -> None:
    await callback.answer()
    await callback.message.answer(
        "🔗 Откройте раздел отзывов Ozon и вставьте черновик вручную:\n"
        "https://www.ozon.ru/\n\n"
        "Автоматическая публикация отключена (ADR-0008)."
    )


@router.callback_query(F.data == "ozon:result:regenerate", OzonState.REVIEW_READY)
async def cb_ozon_result_regenerate(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer("♻️ Генерирую заново...")
    await state.set_state(OzonState.COMPOSING_REVIEW)
    await state.update_data(step=4, likes="")
    await callback.message.answer("Выберите тон отзыва:", reply_markup=_tone_kb())


@router.callback_query(F.data.startswith("ozon:error:"), OzonState.COMPOSING_REVIEW)
async def cb_ozon_error(callback: CallbackQuery, state: FSMContext) -> None:
    """Handle draft generation error recovery (ADR-0010 Stage 5)."""
    action = callback.data.split(":", 2)[2]

    if action == "retry":
        await callback.answer("🔄 Повторяю...")
        await _generate_draft(callback, state)
        return

    if action == "other":
        # Back to provider selection
        await callback.answer()
        await state.set_state(OzonState.PROVIDER_SELECT)
        await callback.message.edit_text(
            "Выберите модель для отзыва:",
            reply_markup=provider_keyboard(str(callback.from_user.id)),
        )
        return

    if action == "template":
        await callback.answer("📄 Использую шаблон...")
        await state.update_data(selected_provider="template")
        await _generate_draft(callback, state)
        return

    if action == "cancel":
        await callback.answer("❌ Отменено")
        await state.clear()
        await callback.message.answer(
            "📦 Домен: Озон — Покупки с умом\n\nВыберите действие:",
            reply_markup=_ozon_menu_kb(),
        )


@router.callback_query(F.data == "ozon:result:cancel", OzonState.REVIEW_READY)
async def cb_ozon_result_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer("❌ Отменено")
    await callback.message.answer(
        "📦 Домен: Озон — Покупки с умом\n\nВыберите действие:",
        reply_markup=_ozon_menu_kb(),
    )
