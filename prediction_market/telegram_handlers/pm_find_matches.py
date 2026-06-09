import asyncio
import html
from datetime import datetime, timezone

import requests
from telegram import Update
from telegram.ext import ContextTypes

from prediction_market.services.equivalent_markets import (
    EquivalentMarket,
    MAX_MATCHES,
    SEARCH_MODES,
    find_equivalent_markets,
)


ADMIN_IDS = [1459737590]


def build_kalshi_url(event_ticker: str) -> str:
    series_ticker = event_ticker.split("-", 1)[0]
    return (
        "https://kalshi.com/markets/"
        f"{series_ticker.lower()}/{event_ticker.lower()}"
    )


def parse_search_args(args: list[str]) -> tuple[int, str]:
    limit = 5
    mode = "all"
    limit_seen = False
    mode_seen = False

    for raw_arg in args:
        arg = raw_arg.lower()
        if arg in SEARCH_MODES and not mode_seen:
            mode = arg
            mode_seen = True
            continue
        if not limit_seen:
            try:
                limit = int(arg)
            except ValueError:
                pass
            else:
                limit_seen = True
                continue
        raise ValueError(
            f"Использование: /pm_find_matches [1-{MAX_MATCHES}] "
            "[live|upcoming|all]"
        )

    if not 1 <= limit <= MAX_MATCHES:
        raise ValueError(
            f"Количество должно быть от 1 до {MAX_MATCHES}"
        )
    return limit, mode


def format_match(match: EquivalentMarket, index: int) -> str:
    poly_url = f"https://polymarket.com/event/{match.polymarket_slug}"
    kalshi_url = build_kalshi_url(match.kalshi_event_ticker)
    starts_at = match.starts_at.strftime("%Y-%m-%d %H:%M UTC")
    event_status = (
        "LIVE"
        if match.starts_at <= datetime.now(timezone.utc)
        else "UPCOMING"
    )
    watch_command = " ".join(
        (
            "/pm_watch",
            match.polymarket_outcomes[0].identifier,
            match.polymarket_outcomes[1].identifier,
            match.kalshi_outcomes[0].identifier,
            match.kalshi_outcomes[1].identifier,
        )
    )
    return "\n".join(
        (
            f"<b>{index}. {html.escape(match.polymarket_event_title)}</b>",
            f"<b>{event_status}</b> | "
            f"{html.escape(match.league.upper())} | "
            f"<code>{starts_at}</code>",
            "",
            f'<a href="{html.escape(poly_url)}">Polymarket</a> | '
            f'<a href="{html.escape(kalshi_url)}">Kalshi</a>',
            "",
            "<b>Команда наблюдения</b>",
            f"<code>{html.escape(watch_command)}</code>",
        )
    )


async def pm_find_matches(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return

    try:
        limit, mode = parse_search_args(context.args)
    except ValueError as error:
        await update.message.reply_text(
            f"❌ {error}"
        )
        return

    status_message = await update.message.reply_text(
        f"🔎 Ищу одинаковые рынки: режим {mode}, максимум {limit}. "
        "с непустым стаканом..."
    )
    try:
        matches = await asyncio.to_thread(
            find_equivalent_markets,
            limit,
            mode,
        )
    except requests.RequestException as error:
        await status_message.edit_text(
            f"❌ Ошибка API при поиске рынков: {error}"
        )
        return
    except Exception as error:
        await status_message.edit_text(
            f"❌ Не удалось выполнить поиск: {error}"
        )
        return

    if not matches:
        await status_message.edit_text(
            "Совпадающие рынки с BID и ASK сейчас не найдены."
        )
        return

    await status_message.edit_text(
        f"✅ Найдено совпадающих рынков: {len(matches)}"
    )
    for index, match in enumerate(matches, start=1):
        await update.message.reply_text(
            format_match(match, index),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
