import asyncio
import json
import os
import datetime
import requests
import re
from concurrent.futures import ThreadPoolExecutor
from telegram import Update
from telegram.ext import ContextTypes
from bot.handlers.poly.ws.kalshi_ws import KalshiWSClient
from dotenv import load_dotenv

from bot.handlers.poly.create_order.pol_market_order import place_market_order_poly
from bot.handlers.poly.create_order.kal_market_order import place_market_order_kal

from bot.handlers.poly.ws.polymarket_ws import PolymarketWSClient
load_dotenv()

ADMIN_IDS = [1459737590]
BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"
GAMMA_API = "https://gamma-api.polymarket.com"

_executor = ThreadPoolExecutor(max_workers=4)
def get_poly_target_price(market: dict) -> float | None:
    slug = market.get("slug", "")
    
    match = re.search(r"^([a-z]+)-updown-\d+m-(\d{10})$", slug)
    if not match:
        return None
    
    asset = match.group(1).upper()   # ETH, BTC и т.д.
    window_ts = int(match.group(2))  # начало окна
    
    # Маппинг актива → Binance symbol (для klines)
    symbol_map = {
        "ETH": "ETHUSDT",
        "BTC": "BTCUSDT", 
        "SOL": "SOLUSDT",
        "MATIC": "MATICUSDT",
    }
    symbol = symbol_map.get(asset, f"{asset}USDT")
    
    try:
        # Binance klines — берём 1-минутную свечу точно на момент открытия окна
        resp = requests.get(
            "https://api.binance.com/api/v3/klines",
            params={
                "symbol": symbol,
                "interval": "1m",
                "startTime": window_ts * 1000,       # в миллисекундах
                "endTime": (window_ts + 60) * 1000,  # +1 минута
                "limit": 1,
            }
        )
        if resp.status_code == 200 and resp.json():
            candle = resp.json()[0]
            open_price = float(candle[1])  # [0]=open_time, [1]=open price
            print(f"[Poly Target] {asset} open @ {window_ts}: {open_price}")
            return open_price
    except Exception as e:
        print(f"[Poly Target] ошибка: {e}")
    
    return None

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

def get_poly_prices_by_url(client, url: str) -> dict | None:
    slug = url.split("polymarket.com/event/")[-1].strip("/")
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
        try:
            tokens = json.loads(tokens)
        except Exception:
            return None

    if not tokens or len(tokens) < 2:
        return None

    yes_token = tokens[0]
    no_token = tokens[1]

    try:
        yes_bid = float(client.get_price(yes_token, side="BUY")["price"]) * 100
        yes_ask = float(client.get_price(yes_token, side="SELL")["price"]) * 100
        no_bid = float(client.get_price(no_token, side="BUY")["price"]) * 100
        no_ask = float(client.get_price(no_token, side="SELL")["price"]) * 100
    except Exception:
        return None

    return {
        "yes_ask": yes_ask,
        "yes_bid": yes_bid,
        "no_ask": no_ask,
        "no_bid": no_bid,
        "title": market.get("question") or event.get("title", slug),
        "target": get_poly_target_price(market),  # <-- TARGET PRICE
    }


def get_poly_prices_by_token(client, token_id: str) -> dict | None:
    response = requests.get(f"{GAMMA_API}/markets", params={"clob_token_ids": token_id})
    if response.status_code != 200 or not response.json():
        return None

    market = response.json()[0]


    response = requests.get(
        "https://clob.polymarket.com/markets/46471065489651663772809356423952992779740072225369357791343531587494622072493"
    )
    print("Poly Market Data:", response.json())



    tokens = market.get("clobTokenIds")
    if isinstance(tokens, str):
        try:
            tokens = json.loads(tokens)
        except Exception:
            return None

    if not tokens or len(tokens) < 2:
        return None

    yes_token = tokens[0]
    no_token = tokens[1]

    try:
        yes_bid = float(client.get_price(yes_token, side="BUY")["price"]) * 100
        yes_ask = float(client.get_price(yes_token, side="SELL")["price"]) * 100
        no_bid = float(client.get_price(no_token, side="BUY")["price"]) * 100
        no_ask = float(client.get_price(no_token, side="SELL")["price"]) * 100
    except Exception:
        return None

    return {
        "yes_ask": yes_ask,
        "yes_bid": yes_bid,
        "no_ask": no_ask,
        "no_bid": no_bid,
        "title": market.get("question", token_id),
        "target": get_poly_target_price(market),  # <-- TARGET PRICE
    }


def get_kal_prices_by_url(url: str) -> dict | None:
    # Из URL берём последний сегмент — это тикер конкретного маркета
    # https://kalshi.com/markets/kxeth15m/eth-15m-price-up-down/KXETH15M-26MAY040945
    ticker = url.split("kalshi.com/markets/")[-1].strip("/").split("/")[-1].upper()
    return get_kal_prices_by_ticker(ticker)


def get_kal_prices_by_ticker(ticker: str) -> dict | None:
    # Сначала пробуем прямой запрос по тикеру
    response = requests.get(f"{BASE_URL}/markets/{ticker.upper()}")

    if response.status_code == 200:
        market = response.json().get("market", {})
        return _extract_kal_prices(market, ticker)

    # Если не нашли — ищем среди открытых маркетов серии
    series_ticker = ticker.split("-")[0]  # KXETH15M

    resp = requests.get(
        f"{BASE_URL}/markets",
        params={"series_ticker": series_ticker, "status": "open", "limit": 100}
    )
    if resp.status_code != 200:
        return None

    markets = resp.json().get("markets", [])

    # Ищем точное совпадение тикера
    for market in markets:
        if market.get("ticker", "").upper() == ticker.upper():
            return _extract_kal_prices(market, ticker)

    # Если точного нет — берём первый ликвидный
    for market in markets:
        try:
            bid = float(market.get("yes_bid_dollars", 0)) * 100
            ask = float(market.get("yes_ask_dollars", 0)) * 100
            if bid > 0 and ask < 100:
                return _extract_kal_prices(market, ticker)
        except Exception:
            continue

    return None


def _extract_kal_prices(market: dict, fallback_title: str) -> dict | None:
    try:
        yes_ask = float(market.get("yes_ask_dollars", 0)) * 100
        yes_bid = float(market.get("yes_bid_dollars", 0)) * 100
        no_ask = float(market.get("no_ask_dollars", 0)) * 100
        no_bid = float(market.get("no_bid_dollars", 0)) * 100
    except Exception:
        return None

    return {
        "yes_ask": yes_ask,
        "yes_bid": yes_bid,
        "no_ask": no_ask,
        "no_bid": no_bid,
        "title": market.get("title") or market.get("yes_sub_title", fallback_title),
        "ticker": market.get("ticker", fallback_title),  # <-- добавь
        "target": market.get("floor_strike"),  # <-- TARGET PRICE
    }

def resolve_poly(client, arg: str) -> dict | None:
    if "polymarket.com" in arg:
        return get_poly_prices_by_url(client, arg)
    elif arg.isdigit():
        return get_poly_prices_by_token(client, arg)
    return None


def resolve_kal(arg: str) -> dict | None:
    if "kalshi.com" in arg:
        return get_kal_prices_by_url(arg)
    else:
        return get_kal_prices_by_ticker(arg)


async def admin_compare(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return

    if not context.args or len(context.args) < 2:
        await update.message.reply_text(
            "❌ Укажи два аргумента\n\n"
            "Примеры:\n"
            "/admin_compare https://polymarket.com/event/... https://kalshi.com/markets/...\n"
            "/admin_compare 10753369...809 KXETH15M-26MAY040500-00"
        )
        return

    arg1 = context.args[0]
    arg2 = context.args[1]
    client = context.bot_data["polymarket"]

    if "polymarket.com" in arg1 or arg1.isdigit():
        poly_arg, kal_arg = arg1, arg2
    elif "kalshi.com" in arg1:
        poly_arg, kal_arg = arg2, arg1
    else:
        poly_arg, kal_arg = arg2, arg1

    loop = asyncio.get_event_loop()

    poly_future = loop.run_in_executor(_executor, lambda: resolve_poly(client, poly_arg))
    kal_future = loop.run_in_executor(_executor, lambda: resolve_kal(kal_arg))
    poly, kal = await asyncio.gather(poly_future, kal_future)

    if not poly:
        await update.message.reply_text(f"❌ Не удалось получить данные Polymarket: {poly_arg}")
        return
    if not kal:
        await update.message.reply_text(f"❌ Не удалось получить данные Kalshi: {kal_arg}")
        return
    print("poly:", poly)
    print("kal:", kal)
    best_yes = ("Polymarket", poly["yes_ask"]) if poly["yes_ask"] <= kal["yes_ask"] else ("Kalshi", kal["yes_ask"])
    best_no = ("Polymarket", poly["no_ask"]) if poly["no_ask"] <= kal["no_ask"] else ("Kalshi", kal["no_ask"])

    now = datetime.datetime.now().strftime("%H:%M:%S")
    lines = [
        f"📊 Сравнение маркетов [{now}]",
        "",
        f"🔵 Polymarket: {poly['title']} | TARGET: {poly['target']}",
        f"  YES — BID: {poly['yes_bid']:.3g}¢  |  ASK: {poly['yes_ask']:.3g}¢  |  SPREAD: {(poly['yes_ask'] - poly['yes_bid']):.3g}¢",
        f"  NO  — BID: {poly['no_bid']:.3g}¢  |  ASK: {poly['no_ask']:.3g}¢  |  SPREAD: {(poly['no_ask'] - poly['no_bid']):.3g}¢",
        "",
        f"🟣 Kalshi: {kal['title']} | TARGET: {kal['target']}",
        f"  YES — BID: {kal['yes_bid']:.3g}¢  |  ASK: {kal['yes_ask']:.3g}¢  |  SPREAD: {(kal['yes_ask'] - kal['yes_bid']):.3g}¢",
        f"  NO  — BID: {kal['no_bid']:.3g}¢  |  ASK: {kal['no_ask']:.3g}¢  |  SPREAD: {(kal['no_ask'] - kal['no_bid']):.3g}¢",
        "",
        "💡 Выгоднее купить:",
        f"  📈 YES: {best_yes[0]} — {best_yes[1]:.3g}¢",
        f"  📉 NO:  {best_no[0]} — {best_no[1]:.3g}¢",
        f"  💰 Арбитраж: {100 - best_yes[1] - best_no[1]:.3g}¢",
    ]


    await update.message.reply_text("\n".join(lines))



    actual_ticker = kal.get("ticker", kal_arg)

    if "polymarket.com" in poly_arg:
        token_id = get_token_id_from_url(poly_arg)
        no_token_id = find_no_token_id(token_id)
    elif poly_arg.isdigit():
        token_id = poly_arg
        no_token_id = find_no_token_id(token_id)
    else:
        token_id = None
        no_token_id = None



    print("[WS] ⏳ Ждём 5 секунд перед 1one_measure")


    await asyncio.sleep(5)

    # перед while — отправляем первое сообщение и сохраняем его
    status_msg = await update.message.reply_text("⏳ Запускаем проверки...")

    """
    poly_target_price = poly.get("target")
    kal_target_price = kal.get("target")
    print(f"[WS] Poly Target Price: {poly_target_price}")
    print(f"[WS] Kalshi Target Price: {kal_target_price}")
    # Проверка совпадения таргетов
    if poly_target_price is not None and kal_target_price is not None:
        diff = abs(poly_target_price - kal_target_price)
        if diff > 0.5:
            await update.message.reply_text(
                f"⚠️ Таргет цены слишком отличаются — маркеты не совпадают\n\n"
                f"🔵 Poly:   ${poly_target_price:.2f}\n"
                f"🟣 Kalshi: ${kal_target_price:.2f}\n"
                f"📏 Разница: ${diff:.2f}"
            )
            return
    """ 

    async def send_ws_update():

        async def get_kalshi_prices():
            kal_ws = KalshiWSClient(
                actual_ticker,
                api_key=os.getenv("KALSHI_API_KEY"),
                api_secret=os.getenv("KALSHI_API_SECRET"),
            )
            try:
                await kal_ws.connect()
                prices = await kal_ws.get_prices()
                return prices
            finally:
                await kal_ws.close()

        async def get_poly_prices():
            if not token_id:
                return None

            poly_ws = PolymarketWSClient(token_id)
            try:
                await poly_ws.connect()
                prices = await poly_ws.get_prices()
                return prices
            finally:
                await poly_ws.close()

        async def one_measure(label: str):
            now = datetime.datetime.now().strftime("%H:%M:%S")

            # 👉 ПАРАЛЛЕЛЬНО
            kal_prices, poly_prices = await asyncio.gather(
                get_kalshi_prices(),
                get_poly_prices()
            )

            if not kal_prices or not poly_prices:
                await update.message.reply_text(f"❌ WS [{now}] ({label}): нет данных")
                return

            # --- Kalshi ---
            kal_yes_bid = kal_prices["yes_bid"]
            kal_no_bid = kal_prices["no_bid"]
            kal_yes_ask = 100 - kal_no_bid
            kal_no_ask = 100 - kal_yes_bid

            # --- Poly ---
            poly_yes_bid = poly_prices["bid"]
            poly_yes_ask = poly_prices["ask"]
            poly_no_bid = 100 - poly_yes_ask
            poly_no_ask = 100 - poly_yes_bid

            # --- Лучшие цены ---
            best_yes = ("Polymarket", poly_yes_ask) if poly_yes_ask <= kal_yes_ask else ("Kalshi", kal_yes_ask)
            best_no = ("Polymarket", poly_no_ask) if poly_no_ask <= kal_no_ask else ("Kalshi", kal_no_ask)

            arbitrage = 100 - best_yes[1] - best_no[1]

            text = (
                f"📊 WS Сравнение маркетов [{now}] ({label})\n\n"

                f"🔵 Polymarket (WS):\n"
                f"  YES — BID: {poly_yes_bid:.3g}¢  |  ASK: {poly_yes_ask:.3g}¢  |  SPREAD: {(poly_yes_ask - poly_yes_bid):.3g}¢\n"
                f"  NO  — BID: {poly_no_bid:.3g}¢  |  ASK: {poly_no_ask:.3g}¢  |  SPREAD: {(poly_no_ask - poly_no_bid):.3g}¢\n\n"

                f"🟣 Kalshi (WS):\n"
                f"  YES — BID: {kal_yes_bid:.3g}¢  |  ASK: {kal_yes_ask:.3g}¢  |  SPREAD: {(kal_yes_ask - kal_yes_bid):.3g}¢\n"
                f"  NO  — BID: {kal_no_bid:.3g}¢  |  ASK: {kal_no_ask:.3g}¢  |  SPREAD: {(kal_no_ask - kal_no_bid):.3g}¢\n\n"

                f"💡 Выгоднее купить:\n"
                f"  📈 YES: {best_yes[0]} — {best_yes[1]:.3g}¢\n"
                f"  📉 NO:  {best_no[0]} — {best_no[1]:.3g}¢\n"
                f"  💰 Арбитраж: {arbitrage:.3g}¢"
            )


            if arbitrage >= 5:

                contracts = 3

                valid_combo_1 = (
                    best_yes[0] == "Kalshi"
                    and best_no[0] == "Polymarket"
                )

                valid_combo_2 = (
                    best_yes[0] == "Polymarket"
                    and best_no[0] == "Kalshi"
                )

                # ❌ если обе стороны на одной бирже
                if not (valid_combo_1 or valid_combo_2):
                    print("[ARBITRAGE] INVALID COMBO")
                    return False

                try:

                    # =====================================================
                    # YES Kalshi + NO Poly
                    # =====================================================

                    if valid_combo_1:

                        # 👉 считаем сумму для Poly
                        poly_amount = contracts * (poly_no_ask / 100)
                        # ❌ Polymarket не принимает ордера < $1
                        if poly_amount < 1:
                            print(f"[ORDER] SKIP: poly_amount < $1 ({poly_amount:.4f})")
                            return False
                        
                        print(
                            f"[ARBITRAGE] BUY YES Kalshi + BUY NO Poly | "
                            f"contracts={contracts} | "
                            f"poly_amount=${poly_amount:.4f}"
                        )

                        # 👉 СНАЧАЛА ОРДЕРА
                        kal_order = place_market_order_kal(
                            client=context.bot_data["kalshi"],
                            ticker=actual_ticker,
                            side="yes",
                            action="buy",
                            count=contracts,
                            max_price=99,
                        )

                        poly_order = place_market_order_poly(
                            client=context.bot_data["polymarket"],
                            token_id=no_token_id,
                            side="no",
                            amount=poly_amount,
                            worst_price=0.99,
                        )

                        print("[ORDER] Kalshi YES:", kal_order)
                        print("[ORDER] Poly NO:", poly_order)

                        await status_msg.edit_text(text)
                        await update.message.reply_text(
                            f"🚨 Арбитраж найден ({arbitrage:.3g}¢)\n\n"
                            f"🟣 BUY YES Kalshi\n"
                            f"🔵 BUY NO Poly\n\n"
                            f"📦 Contracts: {contracts}\n"
                            f"💵 Poly amount: ${poly_amount:.4f}\n\n"
                            f"✅ Ордера успешно открыты"
                        )

                        return True

                    # =====================================================
                    # YES Poly + NO Kalshi
                    # =====================================================

                    elif valid_combo_2:

                        # 👉 считаем сумму для Poly
                        poly_amount = contracts * (poly_yes_ask / 100)
                        # ❌ Polymarket не принимает ордера < $1
                        if poly_amount < 1:
                            print(f"[ORDER] SKIP: poly_amount < $1 ({poly_amount:.4f})")
                            return False

                        print(
                            f"[ARBITRAGE] BUY YES Poly + BUY NO Kalshi | "
                            f"contracts={contracts} | "
                            f"poly_amount=${poly_amount:.4f}"
                        )

                        # 👉 СНАЧАЛА ОРДЕРА
                        poly_order = place_market_order_poly(
                            client=context.bot_data["polymarket"],
                            token_id=token_id,
                            side="yes",
                            amount=poly_amount,
                            worst_price=0.99,
                        )

                        kal_order = place_market_order_kal(
                            client=context.bot_data["kalshi"],
                            ticker=actual_ticker,
                            side="no",
                            action="buy",
                            count=contracts,
                            max_price=99,
                        )

                        print("[ORDER] Poly YES:", poly_order)
                        print("[ORDER] Kalshi NO:", kal_order)

                        await status_msg.edit_text(text)
                        await update.message.reply_text(
                            f"🚨 Арбитраж найден ({arbitrage:.3g}¢)\n\n"
                            f"🔵 BUY YES Poly\n"
                            f"🟣 BUY NO Kalshi\n\n"
                            f"📦 Contracts: {contracts}\n"
                            f"💵 Poly amount: ${poly_amount:.4f}\n\n"
                            f"✅ Ордера успешно открыты"
                        )

                        return True

                except Exception as e:

                    print("[ORDER ERROR]", type(e).__name__, e)

                    await update.message.reply_text(
                        f"❌ Ошибка открытия ордеров:\n"
                        f"{type(e).__name__}: {e}"
                    )

                    return True
         
         
         
         
            await status_msg.edit_text(text)
            return False



        interval = 2  # секунд между проверками

        check_number = 1

        while True:

            print(f"[ARBITRAGE] CHECK #{check_number}")

            opened = await one_measure(str(check_number))

            if opened:
                print("[ARBITRAGE] POSITION OPENED")
                await update.message.reply_text(f"✅ Позиция открыта после проверки #{check_number}")
                return

            check_number += 1
            print(f"[ARBITRAGE] SLEEP {interval}s")
            await asyncio.sleep(interval)


    asyncio.create_task(send_ws_update())
