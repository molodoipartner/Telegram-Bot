import asyncio
import json
import os
import datetime
import aiohttp
import requests
import re
from concurrent.futures import ThreadPoolExecutor
from telegram import Update
from telegram.ext import ContextTypes
from bot.handlers.poly.ws.kalshi_ws import KalshiWSClient
from dotenv import load_dotenv
from bot.handlers.poly.ws.polymarket_eth_ws import PolymarketCryptoPriceWS
from bot.handlers.poly.create_order.pol_market_order import place_market_order_poly
from bot.handlers.poly.create_order.kal_market_order import place_market_order_kal

from bot.handlers.poly.ws.polymarket_ws import PolymarketWSClient
load_dotenv()

ADMIN_IDS = [1459737590]
BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"
GAMMA_API = "https://gamma-api.polymarket.com"

_executor = ThreadPoolExecutor(max_workers=4)



def find_no_token_id(token_id: str) -> str | None:
    response = requests.get(
        f"{GAMMA_API}/markets",
        params={"clob_token_ids": token_id}
    )

    if response.status_code != 200 or not response.json():
        return None

    market = response.json()[0]

    tokens = market.get("clobTokenIds")

    if isinstance(tokens, str):
        try:
            tokens = json.loads(tokens)
        except Exception:
            return None

    if not tokens or len(tokens) < 2:
        return None

    # 👉 если token_id уже YES → возвращаем NO
    if tokens[0] == token_id:
        return tokens[1]

    # 👉 если token_id уже NO → возвращаем YES
    elif tokens[1] == token_id:
        return tokens[0]

    return None



def get_token_id_from_url(url: str) -> str | None:
    try:
        slug = url.split("polymarket.com/event/")[-1].strip("/")

        # 👉 получаем event
        response = requests.get(f"{GAMMA_API}/events", params={"slug": slug})
        if response.status_code != 200 or not response.json():
            return None

        event = response.json()[0]
        markets = event.get("markets", [])
        if not markets:
            return None

        market = markets[0]

        tokens = market.get("clobTokenIds")
        if isinstance(tokens, str):
            tokens = json.loads(tokens)

        if not tokens:
            return None

        # 👉 берём первый (YES токен)
        return tokens[0]

    except Exception as e:
        print(f"[Poly] ❌ Ошибка получения token_id: {e}")
        return None






SLUG_TO_RTDS_SYMBOL = {
    "eth":  "ethusdt",
    "btc":  "btcusdt",
    "sol":  "solusdt",
    "bnb":  "bnbusdt",
    "doge": "dogeusdt",
    "xrp":  "xrpusdt",
}

def get_crypto_symbol_from_url(url: str) -> str | None:
    slug = url.rstrip("/").split("/")[-1]   # eth-updown-15m-1778167800
    prefix = slug.split("-")[0].lower()     # eth
    return SLUG_TO_RTDS_SYMBOL.get(prefix)

async def get_current_market(base_slug: str):
    url = f"https://gamma-api.polymarket.com/events?slug={base_slug}"

    async with aiohttp.ClientSession() as session:
        async with session.get(url) as resp:
            events = await resp.json()

    if not events:
        return None

    event = events[0]

    markets = event.get("markets", [])

    active_markets = [
        m for m in markets
        if m.get("active") and not m.get("closed")
    ]

    if not active_markets:
        return None

    active_markets.sort(
        key=lambda x: x.get("endDate", "")
    )

    market = active_markets[0]

    return {
        "token_id": market["clobTokenIds"][0],
        "end_date": market.get("endDate"),
        "question": market.get("question")
    }



async def admin_compare(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return

    arg1 = context.args[0]
    poly_arg = arg1

    if "polymarket.com" in poly_arg:
        token_id = get_token_id_from_url(poly_arg)
        no_token_id = find_no_token_id(token_id)
        rtds_symbol = get_crypto_symbol_from_url(poly_arg)
    elif poly_arg.isdigit():
        token_id = poly_arg
        no_token_id = find_no_token_id(token_id)
        rtds_symbol = None  # при передаче просто token_id символ неизвестен
    else:
        token_id = None
        no_token_id = None
        rtds_symbol = None

    if token_id is None:
        await update.message.reply_text("⛔ Не удалось определить token_id из аргумента")
        return


    await update.message.reply_text("[WS] ⏳ Ждём 5 секунд перед 1one_measure only Poly")
    print("[WS] ⏳ Ждём 5 секунд перед 1one_measure")

    await asyncio.sleep(5)

    status_msg = await update.message.reply_text("⏳ Запускаем проверки...")

    async def send_ws_update():

        async def get_poly_prices():
            if not token_id:
                return None
            poly_ws = PolymarketWSClient(token_id)
            try:
                await poly_ws.connect()
                return await poly_ws.get_prices()
            finally:
                await poly_ws.close()

        async def get_crypto_price():
            crypto_ws = PolymarketCryptoPriceWS(symbol=rtds_symbol or "ethusdt")
            try:
                await crypto_ws.connect()
                return await crypto_ws.get_price()
            finally:
                await crypto_ws.close()

        async def one_measure(label: str):

            now = datetime.datetime.now().strftime("%H:%M:%S")
            print(f"\n\n[ARBITRAGE] CHECK #{label} at {now}")
            poly_prices, crypto_price = await asyncio.gather(
                get_poly_prices(),
                get_crypto_price()
            )

            if poly_prices is None:
                asyncio.create_task(update.message.reply_text(
                    f"❌ WS [{now}] ({label}): нет данных"
                ))
                return

            yes_bid = poly_prices["bid"]
            yes_ask = poly_prices["ask"]

            no_bid = round(100 - yes_ask, 4) if yes_ask is not None else None
            no_ask = round(100 - yes_bid, 4) if yes_bid is not None else None

            def fmt(val) -> str:
                return f"{val:.3g}¢" if val is not None else "—"

            ticker = (rtds_symbol or "ethusdt").replace("usdt", "").upper()

            text = (
                f"📊 WS [{now}] ({label})\n\n"
                f"💎 {ticker}: ${crypto_price:.2f}\n\n"
                f"YES — BID: {fmt(yes_bid)} | ASK: {fmt(yes_ask)}\n"
                f"NO  — BID: {fmt(no_bid)} | ASK: {fmt(no_ask)}"
            )

            return text  # возвращаем текст, не шлём сразу

        UPDATE_EVERY = 2  # редактировать сообщение каждые N чеков
        interval = 1
        check_number = 1

        while True:


            result = await one_measure(str(check_number))

            if result is None:
                return

            # Отправляем в Telegram только каждые UPDATE_EVERY чеков
            if check_number % UPDATE_EVERY == 0:
                asyncio.create_task(status_msg.edit_text(result))

            check_number += 1
            await asyncio.sleep(interval)

    asyncio.create_task(send_ws_update())