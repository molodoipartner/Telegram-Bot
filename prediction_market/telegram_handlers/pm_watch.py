from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from prediction_market.services.live_orderbook import (
    LiveMarketSession,
    Quote,
)


ADMIN_IDS = [1459737590]
SESSION_KEY = "pm_watch_sessions"
TELEGRAM_UPDATE_SECONDS = 5
SIGNAL_CHECK_SECONDS = 0.1


@dataclass(frozen=True)
class SignalOpportunity:
    poly_outcome: int
    kalshi_outcome: int
    poly_ask: float
    kalshi_ask: float
    total_cost: float
    edge: float

    @property
    def key(self) -> tuple[int, int]:
        return self.poly_outcome, self.kalshi_outcome


@dataclass(frozen=True)
class VirtualPosition:
    poly_outcome: int
    kalshi_outcome: int
    poly_entry_ask: float
    kalshi_entry_ask: float
    entry_cost: float
    entry_edge: float
    opened_at: float

    @property
    def key(self) -> tuple[int, int]:
        return self.poly_outcome, self.kalshi_outcome


@dataclass(frozen=True)
class ExitOpportunity:
    poly_outcome: int
    kalshi_outcome: int
    poly_bid: float
    kalshi_bid: float
    total_proceeds: float
    exit_edge: float
    poly_pnl: float
    kalshi_pnl: float
    virtual_pnl: float
    closed_at: float


def _format_price(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.2f}¢"


def _format_age(updated_at: float | None) -> str:
    if updated_at is None:
        return "нет данных"
    return f"{max(0, time.time() - updated_at):.1f}с назад"


def _format_spread(quote: Quote) -> str:
    if quote.bid is None or quote.ask is None:
        return "—"
    return f"{(quote.ask - quote.bid) * 100:.2f}¢"


def _format_difference(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value * 100:+.2f}¢"


def _format_timestamp(timestamp: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(timestamp))


def _format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}ч {minutes}м {seconds}с"
    if minutes:
        return f"{minutes}м {seconds}с"
    return f"{seconds}с"


def is_kalshi_ready(session: LiveMarketSession) -> bool:
    checker = getattr(getattr(session, "kalshi", None), "is_healthy", None)
    return bool(checker and checker())


def is_polymarket_ready(session: LiveMarketSession) -> bool:
    checker = getattr(
        getattr(session, "polymarket", None),
        "is_healthy",
        None,
    )
    return bool(checker and checker())


def are_markets_ready(session: LiveMarketSession) -> bool:
    return is_polymarket_ready(session) and is_kalshi_ready(session)


def _format_quote(label: str, identifier: str, quote: Quote) -> list[str]:
    return [
        f"<b>{label}</b>",
        f"<code>{identifier}</code>",
        f"BID {_format_price(quote.bid)} | ASK {_format_price(quote.ask)}",
        f"SPREAD <b>{_format_spread(quote)}</b>",
        f"Цена изменилась: {_format_age(quote.updated_at)}",
        f"Последнее событие: {_format_age(quote.event_at or quote.updated_at)}",
    ]


def calculate_live_differences(
    session: LiveMarketSession,
) -> list[tuple[int, int, float | None, float | None]]:
    differences = []
    for poly_index, kalshi_index in ((0, 1), (1, 0)):
        poly_quote = session.state.polymarket[
            session.polymarket_token_ids[poly_index]
        ]
        kalshi_quote = session.state.kalshi[
            session.kalshi_market_tickers[kalshi_index]
        ]
        ask_edge = (
            1.0 - poly_quote.ask - kalshi_quote.ask
            if poly_quote.ask is not None and kalshi_quote.ask is not None
            else None
        )
        bid_edge = (
            poly_quote.bid + kalshi_quote.bid - 1.0
            if poly_quote.bid is not None and kalshi_quote.bid is not None
            else None
        )
        differences.append(
            (
                poly_index + 1,
                kalshi_index + 1,
                ask_edge,
                bid_edge,
            )
        )
    return differences


def calculate_signal_opportunities(
    session: LiveMarketSession,
    minimum_edge_cents: float,
) -> list[SignalOpportunity]:
    poly_quotes = [
        session.state.polymarket[token_id]
        for token_id in session.polymarket_token_ids
    ]
    kalshi_quotes = [
        session.state.kalshi[ticker]
        for ticker in session.kalshi_market_tickers
    ]

    opportunities = []
    for poly_index, kalshi_index in ((0, 1), (1, 0)):
        poly_ask = poly_quotes[poly_index].ask
        kalshi_ask = kalshi_quotes[kalshi_index].ask
        if poly_ask is None or kalshi_ask is None:
            continue

        total_cost = poly_ask + kalshi_ask
        edge = 1.0 - total_cost
        if round(edge * 100, 4) < minimum_edge_cents:
            continue
        opportunities.append(
            SignalOpportunity(
                poly_outcome=poly_index + 1,
                kalshi_outcome=kalshi_index + 1,
                poly_ask=poly_ask,
                kalshi_ask=kalshi_ask,
                total_cost=total_cost,
                edge=edge,
            )
        )
    return sorted(
        opportunities,
        key=lambda opportunity: opportunity.edge,
        reverse=True,
    )


def calculate_exit_opportunity(
    session: LiveMarketSession,
    position: VirtualPosition,
    minimum_exit_edge_cents: float,
) -> ExitOpportunity | None:
    poly_token = session.polymarket_token_ids[position.poly_outcome - 1]
    kalshi_ticker = session.kalshi_market_tickers[
        position.kalshi_outcome - 1
    ]
    poly_bid = session.state.polymarket[poly_token].bid
    kalshi_bid = session.state.kalshi[kalshi_ticker].bid
    if poly_bid is None or kalshi_bid is None:
        return None

    total_proceeds = poly_bid + kalshi_bid
    exit_edge = total_proceeds - 1.0
    if round(exit_edge * 100, 4) < minimum_exit_edge_cents:
        return None
    closed_at = time.time()
    return ExitOpportunity(
        poly_outcome=position.poly_outcome,
        kalshi_outcome=position.kalshi_outcome,
        poly_bid=poly_bid,
        kalshi_bid=kalshi_bid,
        total_proceeds=total_proceeds,
        exit_edge=exit_edge,
        poly_pnl=poly_bid - position.poly_entry_ask,
        kalshi_pnl=kalshi_bid - position.kalshi_entry_ask,
        virtual_pnl=total_proceeds - position.entry_cost,
        closed_at=closed_at,
    )


def format_live_message(
    session: LiveMarketSession,
    signal_config: dict | None = None,
) -> str:
    lines = [
        "<b>Live order book</b>",
        "Внутри кода цены обновляются при каждом WebSocket-событии.",
        "Telegram обновляется раз в 5 секунд.",
        "",
        (
            "Сигналы: "
            f"<b>вход от {signal_config['entry_threshold_cents']:.2f}¢, "
            f"выход от +{signal_config['exit_threshold_cents']:.2f}¢</b>"
            if signal_config and signal_config.get("enabled")
            else "Сигналы: <b>выключены</b>"
        ),
        (
            "Polymarket WS: <b>READY</b>"
            if is_polymarket_ready(session)
            else "Polymarket WS: <b>NOT READY — сделки приостановлены</b>"
        ),
        (
            "Kalshi WS: <b>READY</b>"
            if is_kalshi_ready(session)
            else "Kalshi WS: <b>NOT READY — сделки приостановлены</b>"
        ),
        (
            "Виртуальная позиция: <b>открыта</b>"
            if signal_config and signal_config.get("position")
            else "Виртуальная позиция: <b>нет</b>"
        ),
        "",
        "<b>Polymarket</b>",
    ]
    for index, token_id in enumerate(
        session.polymarket_token_ids,
        start=1,
    ):
        lines.extend(
            _format_quote(
                f"Исход {index}",
                token_id,
                session.state.polymarket[token_id],
            )
        )
        lines.append("")

    lines.append("<b>Kalshi</b>")
    for index, ticker in enumerate(
        session.kalshi_market_tickers,
        start=1,
    ):
        lines.extend(
            _format_quote(
                f"Исход {index}",
                ticker,
                session.state.kalshi[ticker],
            )
        )
        lines.append("")

    lines.append("<b>Перекрёстные арбитражные разницы</b>")
    for (
        poly_outcome,
        kalshi_outcome,
        ask_edge,
        bid_edge,
    ) in calculate_live_differences(session):
        lines.extend(
            (
                f"Poly {poly_outcome} + Kalshi {kalshi_outcome}",
                f"Вход по ASK: <b>{_format_difference(ask_edge)}</b>",
                f"Выход по BID сверх 100¢: "
                f"<b>{_format_difference(bid_edge)}</b>",
                "",
            )
        )

    lines.append("Остановка: /pm_watch_stop")
    return "\n".join(lines)


def format_entry_signal_message(
    session: LiveMarketSession,
    opportunity: SignalOpportunity,
) -> str:
    poly_token = session.polymarket_token_ids[
        opportunity.poly_outcome - 1
    ]
    kalshi_ticker = session.kalshi_market_tickers[
        opportunity.kalshi_outcome - 1
    ]
    return "\n".join(
        (
            "🚨 <b>Prediction Market сигнал</b>",
            "",
            "Теоретическая перекрёстная связка:",
            f"Polymarket исход {opportunity.poly_outcome} ASK: "
            f"<b>{_format_price(opportunity.poly_ask)}</b>",
            f"<code>{poly_token}</code>",
            "",
            f"Kalshi исход {opportunity.kalshi_outcome} ASK: "
            f"<b>{_format_price(opportunity.kalshi_ask)}</b>",
            f"<code>{kalshi_ticker}</code>",
            "",
            f"Общая стоимость: "
            f"<b>{_format_price(opportunity.total_cost)}</b>",
            f"Теоретическая разница: "
            f"<b>{opportunity.edge * 100:.2f}¢</b>",
            "",
            "Без учёта комиссий, проскальзывания и риска исполнения.",
        )
    )


def format_exit_signal_message(
    session: LiveMarketSession,
    position: VirtualPosition,
    opportunity: ExitOpportunity,
) -> str:
    poly_token = session.polymarket_token_ids[
        opportunity.poly_outcome - 1
    ]
    kalshi_ticker = session.kalshi_market_tickers[
        opportunity.kalshi_outcome - 1
    ]
    return "\n".join(
        (
            "✅ <b>Отчёт по виртуальной позиции</b>",
            "",
            f"Вход: <code>{_format_timestamp(position.opened_at)}</code>",
            f"Выход: <code>{_format_timestamp(opportunity.closed_at)}</code>",
            f"Время в позиции: "
            f"<b>{_format_duration(opportunity.closed_at - position.opened_at)}</b>",
            "",
            "<b>Polymarket</b>",
            f"Исход {opportunity.poly_outcome}",
            f"Вход ASK: <b>{_format_price(position.poly_entry_ask)}</b>",
            f"Выход BID: <b>{_format_price(opportunity.poly_bid)}</b>",
            f"Результат: <b>{opportunity.poly_pnl * 100:+.2f}¢</b>",
            f"<code>{poly_token}</code>",
            "",
            "<b>Kalshi</b>",
            f"Исход {opportunity.kalshi_outcome}",
            f"Вход ASK: <b>{_format_price(position.kalshi_entry_ask)}</b>",
            f"Выход BID: <b>{_format_price(opportunity.kalshi_bid)}</b>",
            f"Результат: <b>{opportunity.kalshi_pnl * 100:+.2f}¢</b>",
            f"<code>{kalshi_ticker}</code>",
            "",
            f"Стоимость входа: <b>{_format_price(position.entry_cost)}</b>",
            f"Сумма выхода: <b>{_format_price(opportunity.total_proceeds)}</b>",
            f"Сумма BID сверх 100¢: "
            f"<b>{opportunity.exit_edge * 100:+.2f}¢</b>",
            f"Итоговая виртуальная прибыль: "
            f"<b>{opportunity.virtual_pnl * 100:+.2f}¢</b>",
            "",
            "Виртуальная позиция закрыта. Новые сигналы снова разрешены.",
        )
    )


async def _signal_loop(
    context,
    session_key: tuple[int, int],
    session: LiveMarketSession,
    chat_id: int,
):
    while True:
        sessions = context.application.bot_data.setdefault(SESSION_KEY, {})
        entry = sessions.get(session_key)
        if entry is None:
            return

        signal_config = entry["signals"]
        if not signal_config["enabled"]:
            await asyncio.sleep(SIGNAL_CHECK_SECONDS)
            continue

        if not are_markets_ready(session):
            if signal_config["position"] is None:
                signal_config["active_keys"] = set()
            await asyncio.sleep(SIGNAL_CHECK_SECONDS)
            continue

        opportunities = calculate_signal_opportunities(
            session,
            signal_config["entry_threshold_cents"],
        )
        current_keys = {
            opportunity.key for opportunity in opportunities
        }
        position = signal_config["position"]

        if position is not None:
            exit_opportunity = calculate_exit_opportunity(
                session,
                position,
                signal_config["exit_threshold_cents"],
            )
            signal_config["active_keys"] = current_keys
            if exit_opportunity is not None:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=format_exit_signal_message(
                        session,
                        position,
                        exit_opportunity,
                    ),
                    parse_mode="HTML",
                )
                signal_config["position"] = None
            await asyncio.sleep(SIGNAL_CHECK_SECONDS)
            continue

        opportunity = next(
            (
                candidate
                for candidate in opportunities
                if candidate.key not in signal_config["active_keys"]
            ),
            None,
        )
        signal_config["active_keys"] = current_keys
        if opportunity is not None:
            await context.bot.send_message(
                chat_id=chat_id,
                text=format_entry_signal_message(session, opportunity),
                parse_mode="HTML",
            )
            signal_config["position"] = VirtualPosition(
                poly_outcome=opportunity.poly_outcome,
                kalshi_outcome=opportunity.kalshi_outcome,
                poly_entry_ask=opportunity.poly_ask,
                kalshi_entry_ask=opportunity.kalshi_ask,
                entry_cost=opportunity.total_cost,
                entry_edge=opportunity.edge,
                opened_at=time.time(),
            )
        await asyncio.sleep(SIGNAL_CHECK_SECONDS)


async def _stop_session(context, session_key: tuple[int, int]) -> bool:
    sessions = context.application.bot_data.setdefault(SESSION_KEY, {})
    entry = sessions.pop(session_key, None)
    if entry is None:
        return False

    entry["task"].cancel()
    await asyncio.gather(entry["task"], return_exceptions=True)
    return True


async def _run_session(
    context,
    session_key: tuple[int, int],
    session: LiveMarketSession,
    message,
    chat_id: int,
):
    signal_task = None
    try:
        await session.start()
        await session.wait_for_quotes()
        signal_task = asyncio.create_task(
            _signal_loop(
                context,
                session_key,
                session,
                chat_id,
            )
        )

        while True:
            sessions = context.application.bot_data.setdefault(
                SESSION_KEY,
                {},
            )
            entry = sessions.get(session_key)
            signal_config = entry["signals"] if entry else None
            text = format_live_message(session, signal_config)
            try:
                await message.edit_text(text, parse_mode="HTML")
            except BadRequest as error:
                if "message is not modified" not in str(error).lower():
                    raise
            await asyncio.sleep(TELEGRAM_UPDATE_SECONDS)
    except asyncio.CancelledError:
        raise
    except Exception as error:
        await message.edit_text(f"❌ Live-наблюдение остановлено: {error}")
    finally:
        if signal_task is not None:
            signal_task.cancel()
            await asyncio.gather(signal_task, return_exceptions=True)
        await session.close()
        sessions = context.application.bot_data.setdefault(SESSION_KEY, {})
        current = sessions.get(session_key)
        if current and current.get("session") is session:
            sessions.pop(session_key, None)


async def pm_watch(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return
    if len(context.args) != 4:
        await update.message.reply_text(
            "❌ Использование:\n"
            "<code>/pm_watch POLY_TOKEN_1 POLY_TOKEN_2 "
            "KALSHI_TICKER_1 KALSHI_TICKER_2</code>",
            parse_mode="HTML",
        )
        return

    api_key = os.getenv("KALSHI_API_KEY")
    api_secret = os.getenv("KALSHI_API_SECRET")
    if not api_key or not api_secret:
        await update.message.reply_text(
            "❌ В .env отсутствуют KALSHI_API_KEY или KALSHI_API_SECRET"
        )
        return

    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    session_key = (chat_id, user_id)
    await _stop_session(context, session_key)

    poly_tokens = context.args[:2]
    kalshi_tickers = [ticker.upper() for ticker in context.args[2:]]
    status_message = await update.message.reply_text(
        "⏳ Подключаю WebSocket Polymarket и Kalshi..."
    )

    try:
        session = LiveMarketSession(
            polymarket_token_ids=poly_tokens,
            kalshi_market_tickers=kalshi_tickers,
            kalshi_api_key=api_key,
            kalshi_api_secret=api_secret,
        )
    except Exception as error:
        await status_message.edit_text(
            f"❌ Не удалось подготовить WebSocket: {error}"
        )
        return

    task = context.application.create_task(
        _run_session(
            context,
            session_key,
            session,
            status_message,
            chat_id,
        )
    )
    sessions = context.application.bot_data.setdefault(SESSION_KEY, {})
    sessions[session_key] = {
        "session": session,
        "task": task,
        "signals": {
            "enabled": False,
            "entry_threshold_cents": 1.0,
            "exit_threshold_cents": 0.0,
            "active_keys": set(),
            "position": None,
        },
    }


async def pm_watch_stop(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return

    session_key = (update.effective_chat.id, update.effective_user.id)
    stopped = await _stop_session(context, session_key)
    await update.message.reply_text(
        "✅ Live-наблюдение остановлено"
        if stopped
        else "Активного live-наблюдения нет"
    )


def _current_session_entry(update: Update, context):
    session_key = (update.effective_chat.id, update.effective_user.id)
    sessions = context.application.bot_data.setdefault(SESSION_KEY, {})
    return sessions.get(session_key)


async def pm_signals_on(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return

    entry_threshold_cents = 1.0
    exit_threshold_cents = 0.0
    if len(context.args) > 2:
        await update.message.reply_text(
            "❌ Использование: /pm_signals_on "
            "[разница_входа_в_центах] [разница_выхода_в_центах]"
        )
        return
    if context.args:
        try:
            entry_threshold_cents = float(
                context.args[0].replace(",", ".")
            )
            if len(context.args) == 2:
                exit_threshold_cents = float(
                    context.args[1].replace(",", ".")
                )
        except ValueError:
            await update.message.reply_text(
                "❌ Использование: /pm_signals_on "
                "[разница_входа_в_центах] [разница_выхода_в_центах]"
            )
            return
    if (
        entry_threshold_cents < 0
        or entry_threshold_cents >= 100
        or exit_threshold_cents < 0
        or exit_threshold_cents >= 100
    ):
        await update.message.reply_text(
            "❌ Обе разницы должны быть от 0 до 99.99 цента"
        )
        return

    entry = _current_session_entry(update, context)
    if entry is None:
        await update.message.reply_text(
            "Сначала запусти live-наблюдение через /pm_watch"
        )
        return

    entry["signals"].update(
        {
            "enabled": True,
            "entry_threshold_cents": entry_threshold_cents,
            "exit_threshold_cents": exit_threshold_cents,
            "active_keys": set(),
            "position": None,
        }
    )
    await update.message.reply_text(
        "✅ Сигналы включены\n"
        f"Вход по ASK при разнице от: {entry_threshold_cents:.2f}¢\n"
        f"Выход, когда сумма BID выше 100¢ минимум на: "
        f"{exit_threshold_cents:.2f}¢\n"
        "Сделки разрешены только при статусе READY у Polymarket и Kalshi."
    )


async def pm_signals_off(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return

    entry = _current_session_entry(update, context)
    if entry is None:
        await update.message.reply_text(
            "Активного live-наблюдения нет"
        )
        return

    entry["signals"].update(
        {
            "enabled": False,
            "active_keys": set(),
            "position": None,
        }
    )
    await update.message.reply_text(
        "✅ Сигналы выключены. Live-наблюдение продолжает работать."
    )
