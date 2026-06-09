import asyncio
import json
import os
import datetime
from pathlib import Path
import aiohttp
import requests
import re
from concurrent.futures import ThreadPoolExecutor
from telegram import Update
from telegram.ext import ContextTypes
from prediction_market.websocket.kalshi_ws import KalshiWSClient
from dotenv import load_dotenv
from prediction_market.websocket.polymarket_eth_ws import PolymarketCryptoPriceWS
from prediction_market.orders.polymarket import place_market_order_poly
from prediction_market.orders.kalshi import place_market_order_kal
import time
from prediction_market.websocket.polymarket_ws import PolymarketWSClient
load_dotenv()

ADMIN_IDS = [1459737590]
BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"
GAMMA_API = "https://gamma-api.polymarket.com"

_executor = ThreadPoolExecutor(max_workers=4)



def get_window_size_from_url(url: str) -> int:
    slug = url.rstrip("/").split("/")[-1]
    for part in slug.split("-"):
        if part.endswith("m") and part[:-1].isdigit():
            return int(part[:-1]) * 60
    return 900  # fallback 15m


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

def get_token_id_from_url(url: str, window_size: int) -> str | None:
    try:
        slug = url.split("polymarket.com/event/")[-1].strip("/")
        base_slug = re.sub(r"-\d+$", "", slug)

        # Вычисляем timestamp текущего активного окна
        current_ts = (int(time.time()) // window_size) * window_size
        active_slug = f"{base_slug}-{current_ts}"

        response = requests.get(f"{GAMMA_API}/events", params={"slug": active_slug})
        if response.status_code != 200 or not response.json():
            # Fallback: следующее окно
            next_ts = current_ts + window_size
            active_slug = f"{base_slug}-{next_ts}"
            response = requests.get(f"{GAMMA_API}/events", params={"slug": active_slug})
            if response.status_code != 200 or not response.json():
                return None

        event = response.json()[0]
        markets = event.get("markets", [])
        if not markets:
            return None

        market = markets[0]
        question = market.get("question")
        tokens = market.get("clobTokenIds")
        if isinstance(tokens, str):
            tokens = json.loads(tokens)

        return question, tokens[0] if tokens else None

    except Exception as e:
        print(f"[Poly] ❌ Ошибка получения token_id: {e}")
        return None
    

def get_symbol_from_url(url: str) -> str:
    return url.rstrip("/").split("/")[-1].split("-")[0].upper()


async def admin_compare(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return

    arg1 = context.args[0]
    poly_arg = arg1
    window_size = get_window_size_from_url(poly_arg)

    if "polymarket.com" in poly_arg:
        question, token_id = get_token_id_from_url(poly_arg, window_size)
        no_token_id = find_no_token_id(token_id)
        rtds_symbol = get_symbol_from_url(poly_arg)
    else:
        token_id = None
        no_token_id = None
        rtds_symbol = None

    print("symbol", rtds_symbol)


    
    if token_id is None:
        await update.message.reply_text("⛔ Не удалось определить token_id из аргумента")
        return


    await update.message.reply_text("[WS] ⏳ Ждём 5 секунд перед 1one_measure only Poly")
    print("[WS] ⏳ Ждём 10 секунд перед 1one_measure")

    await asyncio.sleep(5)
    cryptows = PolymarketCryptoPriceWS(
            symbol=(rtds_symbol.lower() + "/usd")
        )
    await cryptows.connect()
    print("[WS] ✅ Получаем initial crypto price...")

    await asyncio.sleep(5)

   
    status_msg = await update.message.reply_text("⏳ Запускаем проверки...")

    async def send_ws_update():
        nonlocal token_id
        nonlocal question
        poly_ws: PolymarketWSClient | None = None

        async def get_crypto_price():
            price = await cryptows.get_price()
            print(f"[RTDS] {rtds_symbol} price: {price}")
            return price

        def format_window_title(start_ts: int, window_size: int):
            start_dt = datetime.datetime.fromtimestamp(start_ts)
            end_dt = start_dt + datetime.timedelta(seconds=window_size)
            return (
                f"{start_dt.strftime('%H:%M:%S')} - "
                f"{end_dt.strftime('%H:%M:%S')}"
            )

        async def one_measure(
            label: str,
            target_price: float | None,
            event_title: str,
        ):
            now = datetime.datetime.now().strftime("%H:%M:%S")
            print(f"\n\n[ARBITRAGE] CHECK #{label} at {now}")

            poly_prices, crypto_price = await asyncio.gather(
                poly_ws.get_prices(),
                get_crypto_price()
            )

            print("Crypto price:", crypto_price)

            if poly_prices is None:
                asyncio.create_task(
                    update.message.reply_text(
                        f"❌ WS [{now}] ({label}): нет данных"
                    )
                )
                return None, crypto_price

            yes_bid = poly_prices["bid"]
            yes_ask = poly_prices["ask"]
            print(f"Poly WS — YES BID: {yes_bid}, YES ASK: {yes_ask}")

            no_bid = round(100 - yes_ask, 4) if yes_ask is not None else None
            no_ask = round(100 - yes_bid, 4) if yes_bid is not None else None

            def fmt(val) -> str:
                if val is None:
                    return "—"
                if val >= 100:
                    return "нет асков"
                if val <= 0:
                    return "нет бидов"
                return f"{val:.3g}¢"

            ticker = rtds_symbol
            target_str = f"${target_price:.3f}" if target_price is not None else "—"
            
            seconds_left = state["next_window_time"] - int(time.time())
            minutes_left = seconds_left // 60
            secs_left = seconds_left % 60
            time_left_str = f"{minutes_left}м {secs_left}с" if minutes_left > 0 else f"{secs_left}с"

            text = (
                f"📊 WS [{now}] ({label})\n\n"
                f"🕒 Event: {event_title}\n\n"
                f"⏱ Осталось: {time_left_str}\n\n"
                f"💎 {ticker}: ${crypto_price:.3f}\n"
                f"🎯 Target: {target_str}\n\n"
                f"YES — BID: {fmt(yes_bid)} | ASK: {fmt(yes_ask)}\n"
                f"NO  — BID: {fmt(no_bid)} | ASK: {fmt(no_ask)}"
            )


            deviation = round((crypto_price - target_price) / target_price * 100, 4) if target_price else None

            state["history"].append({
                "t": int(time.time()),
                "time": now,
                "crypto_price": crypto_price,
                "target_price": target_price,
                "deviation_pct": deviation,   # отклонение цены от таргета в %
                "yes_bid": yes_bid,
                "yes_ask": yes_ask,
                "no_bid": no_bid,
                "no_ask": no_ask,
                "yes_mid": round((yes_bid + yes_ask) / 2, 4) if yes_bid and yes_ask else None,  # середина спреда YES
                "spread": round(yes_ask - yes_bid, 4) if yes_bid and yes_ask else None,          # ширина спреда
                "seconds_left": state["next_window_time"] - int(time.time()),                    # сколько секунд до конца окна
            })

            return text, crypto_price

                # Shared state между двумя тасками
  
        state = {
            "question": question,
            "target_price": None,
            "event_title": format_window_title(
                (int(time.time()) // window_size) * window_size,
                window_size
            ),
            "token_id": token_id,
            "next_window_time": (int(time.time()) // window_size) * window_size + window_size,
            "history": [],
        }

        async def _immediate_measure():
            result, _ = await one_measure(
                "INSTANT",
                state["target_price"],
                state["event_title"],
            )
            if result:
                asyncio.create_task(status_msg.edit_text(result))

        async def reconnect_poly(tid: str):
            nonlocal poly_ws

            # Подключаем новый пока старый ещё живёт
            new_ws = PolymarketWSClient(tid)
            await new_ws.connect()  # коннектимся заранее

            # Только после успешного подключения закрываем старый
            old_ws = poly_ws
            poly_ws = new_ws
            print("New ws connected")
            if old_ws is not None:
                await old_ws.close()

            print(f"[PolyWS] 🔄 Reconnected: {tid[:8]}... at {time.strftime('%H:%M:%S')}")
            # ── Моментальный замер сразу после коннекта ──
            asyncio.create_task(_immediate_measure())
            # ─────────────────────────────────────────────

        await reconnect_poly(token_id)

        # ─────────────────────────────────────────────
        # Таск 1: следит за окнами, обновляет таргет
        # ─────────────────────────────────────────────
        async def window_watcher():
            nonlocal token_id
            nonlocal question
            async def sleep_until_next_window():
                now_ts = time.time()
                current_window_start = (int(now_ts) // window_size) * window_size
                next_window_time = current_window_start + window_size
                state["next_window_time"] = next_window_time
                sleep_for = next_window_time - now_ts
                print(f"[WATCHER] ⏳ Следующее окно через {sleep_for:.2f} сек")
                await asyncio.sleep(sleep_for)

            state["target_price"] = cryptows.instrument
            print(f"[WATCHER] 🎯 Initial target: {state['target_price']}")

            while True:
                await sleep_until_next_window()

                # ── Сохраняем завершённый раунд ──────────────────
                if state["history"]:
                    old_target = state["target_price"]
                    record = {
                        "question": state["question"],
                        "event_title": state["event_title"],
                        "token_id": state["token_id"],
                        "target_price": old_target,
                        "history": state["history"],
                    }
                    path = Path(__file__).resolve().parents[1] / "data" / "market_history.json"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
                    existing.append(record)
                    path.write_text(
                        json.dumps(existing, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    state["history"] = []
                # ─────────────────────────────────────────────────

                state["target_price"] = None
                print(f"[WATCHER] 🎯 New window target: {state['target_price']}")

                new_question, new_token_id = get_token_id_from_url(poly_arg, window_size)
                if new_token_id and new_token_id != token_id:
                    token_id = new_token_id
                    state["token_id"] = token_id
                    state["question"] = new_question
                    print(f"Connecting to new token_id {token_id[:8]}... at {time.strftime('%H:%M:%S')}")
                    await reconnect_poly(token_id)
                    print(f"[WATCHER] ✅ New token_id: {token_id[:8]}... at {time.strftime('%H:%M:%S')}")

                current_window_start = (int(time.time()) // window_size) * window_size
                state["event_title"] = format_window_title(current_window_start, window_size)
        # ─────────────────────────────────────────────
        # Таск 2: основной цикл измерений
        async def measure_loop():
            UPDATE_EVERY_SECONDS = 2
            check_number = 1
            last_tg_update = 0

            while True:
                interval = 1.0
                now_ts = time.time()
                
                if state["target_price"] is None:
                    state["target_price"] = cryptows.instrument

                result, _ = await one_measure(
                    str(check_number),
                    state["target_price"],
                    state["event_title"],
                )


                if result is None:
                    check_number += 1
                    await asyncio.sleep(interval)
                    continue

                now_ts = time.time()
                if now_ts - last_tg_update >= UPDATE_EVERY_SECONDS:
                    asyncio.create_task(status_msg.edit_text(result))
                    last_tg_update = now_ts

                check_number += 1
                await asyncio.sleep(interval)


        await asyncio.gather(
            window_watcher(),
            measure_loop()
        )


    asyncio.create_task(send_ws_update())
