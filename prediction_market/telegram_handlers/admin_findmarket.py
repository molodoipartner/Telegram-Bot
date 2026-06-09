# bot/handlers/admin_findmarket.py

import json
import requests
from telegram import Update
from telegram.ext import ContextTypes

ADMIN_IDS = [1459737590]
GAMMA_API = "https://gamma-api.polymarket.com"
KAL_BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"


def is_liquid_kal(market: dict) -> bool:
    try:
        bid = float(market.get("yes_bid_dollars", 0)) * 100
        ask = float(market.get("yes_ask_dollars", 0)) * 100
        return bid > 0 and ask < 100
    except Exception:
        return False

def is_liquid_poly(market: dict, client) -> bool:
    tokens = market.get("clobTokenIds")
    if isinstance(tokens, str):
        try:
            tokens = json.loads(tokens)
        except Exception:
            return False
    if not tokens:
        return False
    try:
        ask = float(client.get_price(tokens[0], side="BUY")["price"]) * 100
        bid = float(client.get_price(tokens[0], side="SELL")["price"]) * 100
        return bid > 0 and ask > 0
    except Exception:
        return False


def format_market_poly(market: dict, client) -> list[str]:
    question = market.get("question", "—")
    condition_id = market.get("conditionId", "—")

    tokens = market.get("clobTokenIds")
    if isinstance(tokens, str):
        try:
            tokens = json.loads(tokens)
        except Exception:
            tokens = []

    if not tokens:
        return [f"🔴 {question} — токены не найдены", ""]

    token_yes = tokens[0]
    token_no = tokens[1] if len(tokens) > 1 else None

    try:
        bid = float(client.get_price(token_yes, side="BUY")["price"])
        ask = float(client.get_price(token_yes, side="SELL")["price"])
        bid_c, ask_c, spread_c = bid * 100, ask * 100, (ask - bid) * 100

        lines = [
            f"🟢 {question}",
            f"  BID: {bid_c:.3g}¢  |  ASK: {ask_c:.3g}¢  |  SPREAD: {spread_c:.3g}¢",
            f"  YES: <code>{token_yes}</code>",
        ]
        if token_no:
            lines.append(f"  NO:  <code>{token_no}</code>")
        lines.append("")
        return lines
    except Exception:
        return [f"🔴 {question} — цена недоступна", f"  `{condition_id}`", ""]

def format_market_kal(market: dict) -> list[str]:
    subtitle = market.get("yes_sub_title") or market.get("title") or market.get("ticker", "—")
    ticker = market.get("ticker", "—")
    status = market.get("status", "")
    status_icon = "🟢" if status == "active" else "🔴"
    try:
        bid_c = float(market.get("yes_bid_dollars", 0)) * 100
        ask_c = float(market.get("yes_ask_dollars", 0)) * 100
        spread_c = ask_c - bid_c
        return [
            f"{status_icon} {subtitle}",
            f"  BID: {bid_c:.3g}¢  |  ASK: {ask_c:.3g}¢  |  SPREAD: {spread_c:.3g}¢",
            f"  <code>{ticker}</code>",
            "",
        ]
    except Exception:
        return [f"{status_icon} {subtitle} — цена недоступна", f"  `{ticker}`", ""]


async def admin_findmarket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return

    if not context.args:
        await update.message.reply_text(
            "❌ Вставь ссылку на маркет\n\n"
            "Polymarket: /admin_findmarket https://polymarket.com/event/bitcoin-up-or-down-...\n"
            "Kalshi:     /admin_findmarket https://kalshi.com/markets/kxeth15m/..."
        )
        return

    url = context.args[0]
    client = context.bot_data["polymarket"]
    lines = []

    # --- POLYMARKET ---
    if "polymarket.com" in url:
        slug = url.split("polymarket.com/event/")[-1].strip("/")

        response = requests.get(f"{GAMMA_API}/events", params={"slug": slug})
        if response.status_code != 200 or not response.json():
            await update.message.reply_text(f"❌ Событие не найдено: {slug}")
            return

        event = response.json()[0]
        markets = event.get("markets", [])

        liquid = [m for m in markets if is_liquid_poly(m, client)]
        if not liquid:
            liquid = markets[:10]

        lines.append(f"🔵 Polymarket")
        lines.append(f"📋 {event.get('title', '—')}")
        lines.append(f"📊 Маркетов: {len(markets)} (показано: {len(liquid)})")
        lines.append("")
        for market in liquid:
            lines.extend(format_market_poly(market, client))

    # --- KALSHI ---
    elif "kalshi.com" in url:
        ticker = url.split("kalshi.com/markets/")[-1].strip("/").split("/")[-1].upper()

        resp = requests.get(
            f"{KAL_BASE_URL}/events/{ticker}",
            params={"with_nested_markets": "true"}
        )

        if resp.status_code == 200:
            event = resp.json().get("event", {})
            markets = event.get("markets", [])

            liquid = [m for m in markets if is_liquid_kal(m)]
            if not liquid:
                liquid = markets[:10]

            lines.append(f"🟣 Kalshi")
            lines.append(f"📋 {event.get('title', ticker)}")
            lines.append(f"📊 Маркетов: {len(markets)} (показано: {len(liquid)})")
            lines.append("")
            for market in liquid:
                lines.extend(format_market_kal(market))
        else:
            resp = requests.get(
                f"{KAL_BASE_URL}/markets",
                params={"series_ticker": ticker, "status": "open", "limit": 50}
            )
            markets = resp.json().get("markets", []) if resp.status_code == 200 else []

            if not markets:
                resp = requests.get(
                    f"{KAL_BASE_URL}/markets",
                    params={"series_ticker": ticker, "limit": 20}
                )
                markets = resp.json().get("markets", []) if resp.status_code == 200 else []

            if not markets:
                await update.message.reply_text(f"❌ Ничего не найдено: {ticker}")
                return

            liquid = [m for m in markets if is_liquid_kal(m)]
            if not liquid:
                liquid = markets[:10]

            lines.append(f"🟣 Kalshi")
            lines.append(f"📋 {ticker}")
            lines.append(f"📊 Маркетов: {len(markets)} (показано: {len(liquid)})")
            lines.append("")
            for market in liquid:
                lines.extend(format_market_kal(market))

    else:
        await update.message.reply_text(
            "❌ Не распознана ссылка\n"
            "Поддерживается: polymarket.com и kalshi.com"
        )
        return

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")