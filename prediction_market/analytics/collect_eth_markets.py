import json
import time
import asyncio
import aiohttp
from pathlib import Path
from datetime import datetime, timezone

BASE_SLUG = "eth-updown-5m"
WINDOW_SIZE = 5 * 60

GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"

# ── ДОБАВЛЕНО 1 ──────────────────────────────────────────────────────
# Адрес Chainlink ETH/USD на Ethereum Mainnet + бесплатный RPC
CHAINLINK_ETH_USD = "0x5f4eC3Df9cbd43714FE2740f5E3616155c5b8419"
ETH_RPC = "https://rpc.ankr.com/eth/c69ee25a567cd19274f66f819b55343fde1d631a576e32d7c9fa15da03a43294"
# ─────────────────────────────────────────────────────────────────────

OUTPUT_FILE = Path(__file__).parent / "data" / "eth_updown_5m.json"


def iso_to_ts(iso: str) -> int:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return int(dt.timestamp())


# ── ДОБАВЛЕНО 2 ──────────────────────────────────────────────────────
# Три функции для работы с Chainlink.
# Ethereum не понимает Python — он понимает hex-строки.
# Поэтому: кодируем запрос в hex → отправляем → декодируем ответ.

async def chainlink_call(session, data):
    """Отправляет вызов к контракту Chainlink через JSON-RPC."""
    payload = {
        "jsonrpc": "2.0", "method": "eth_call", "id": 1,
        "params": [{"to": CHAINLINK_ETH_USD, "data": data}, "latest"],
    }
    headers = {"Content-Type": "application/json"}
    async with session.post(ETH_RPC, json=payload, headers=headers,
                            timeout=aiohttp.ClientTimeout(total=10)) as r:
        print(f"[debug] HTTP {r.status}")
        response = await r.json()
        print(f"[debug] ответ RPC: {response}")
        return response.get("result")


async def get_latest_round(session):
    """Возвращает номер последнего раунда Chainlink."""
    # 0xfeaf968c — это имя функции latestRoundData(), закодированное в hex
    raw = await chainlink_call(session, "0xfeaf968c")
    print(f"[debug] raw от latestRoundData: {raw}")
    print(f"[debug] длина raw: {len(raw) if raw else 0}, нужно минимум {2 + 5 * 64}")
    if not raw or len(raw) < 2 + 5 * 64:
        return None
    data = raw[2:]
    round_id = int(data[0:64], 16)
    print(f"[debug] roundId: {round_id}")
    return round_id


async def get_price_at(session, target_ts, latest_round_id):
    """
    Ищет цену ETH на момент target_ts.
    Делает бинарный поиск по раундам: каждый раунд — это обновление цены.
    За ~20 запросов находит нужный момент.
    """
    # roundId = phaseId (старшие 64 бита) + aggregatorRoundId (младшие 64 бита)
    phase = latest_round_id >> 64
    lo, hi = 1, latest_round_id & 0xFFFFFFFFFFFFFFFF
    best = None

    for _ in range(40):
        if lo > hi:
            break
        mid = (lo + hi) // 2
        round_id = (phase << 64) | mid

        # 0x9a6fc8f5 — имя функции getRoundData(uint80), + аргумент
        data = "0x9a6fc8f5" + format(round_id, "064x")
        raw = await chainlink_call(session, data)

        if not raw or len(raw) < 2 + 5 * 64:
            hi = mid - 1
            continue

        d = raw[2:]
        updated_at = int(d[192:256], 16)  # 4-е поле ответа
        answer     = int(d[64:128],  16)  # 2-е поле ответа — цена × 10^8

        if updated_at == 0:       # незавершённый раунд
            hi = mid - 1
        elif updated_at <= target_ts:
            best = answer / 1e8   # делим на 10^8, получаем доллары
            print(f"[debug price] round={mid} updated_at={updated_at} target={target_ts} answer_raw={answer} price={best:.2f}")
            lo = mid + 1
        else:
            hi = mid - 1

    return best
# ─────────────────────────────────────────────────────────────────────


async def fetch_event(session: aiohttp.ClientSession, slug: str) -> dict | None:
    async with session.get(f"{GAMMA_API}/events", params={"slug": slug}) as resp:
        if resp.status != 200:
            return None
        data = await resp.json()
        return data[0] if data else None


async def fetch_price_history(
    session: aiohttp.ClientSession,
    token_id: str,
    start_ts: int,
    end_ts: int,
) -> list[dict]:
    async with session.get(
        f"{CLOB_API}/prices-history",
        params={"market": token_id, "startTs": start_ts, "endTs": end_ts, "fidelity": 1},
    ) as resp:
        if resp.status != 200:
            return []
        raw = (await resp.json()).get("history", [])

    for point in raw:
        dt = datetime.fromtimestamp(point["t"], tz=timezone.utc)
        point["time"] = dt.strftime("%H:%M:%S")

    return raw


def parse_event(event: dict) -> dict:
    market = event.get("markets", [{}])[0]
    metadata = event.get("eventMetadata", {})

    clob_token_ids = market.get("clobTokenIds", "[]")
    if isinstance(clob_token_ids, str):
        clob_token_ids = json.loads(clob_token_ids)

    outcome_prices = market.get("outcomePrices", "[]")
    if isinstance(outcome_prices, str):
        outcome_prices = json.loads(outcome_prices)

    return {
        "slug":             event.get("slug"),
        "question":         market.get("question"),
        "start_time":       event.get("startTime"),
        "closed_time":      event.get("closedTime"),
        "price_to_beat":    metadata.get("priceToBeat"),
        "final_price":      metadata.get("finalPrice"),
        "outcome_prices":   outcome_prices,
        "last_trade_price": market.get("lastTradePrice"),
        "volume":           market.get("volume"),
        "clob_token_ids":   clob_token_ids,
        "price_history":    [],
    }


async def process_window(
    session: aiohttp.ClientSession,
    ts: int,
    latest_round_id: int,  # ── ИЗМЕНЕНО: добавили параметр
) -> dict | None:
    slug = f"{BASE_SLUG}-{ts}"

    event = await fetch_event(session, slug)
    if not event:
        print(f"[✗] {slug} — не найден")
        return None

    parsed = parse_event(event)
    up_token_id = parsed["clob_token_ids"][0] if parsed["clob_token_ids"] else None

    if up_token_id and parsed["start_time"] and parsed["closed_time"]:
        start_ts = iso_to_ts(parsed["start_time"])
        end_ts   = iso_to_ts(parsed["closed_time"])
        history  = await fetch_price_history(session, up_token_id, start_ts, end_ts)

        # ── ДОБАВЛЕНО 3 ──────────────────────────────────────────────
        # Для каждой точки истории запрашиваем цену ETH от Chainlink
        for point in history:
            point["price"] = await get_price_at(session, point["t"], latest_round_id)
        # ─────────────────────────────────────────────────────────────

        parsed["price_history"] = history
        print(f"[✓] {slug}  points={len(history)}  priceToBeat={parsed['price_to_beat']}  finalPrice={parsed['final_price']}")
    else:
        print(f"[✓] {slug}  (нет token_id)")

    return parsed


async def get_past_windows(limit: int = 10, chunk_size: int = 20) -> list[dict]:
    now_ts = int(time.time())
    current_window = (now_ts // WINDOW_SIZE) * WINDOW_SIZE

    timestamps = [
        current_window - i * WINDOW_SIZE
        for i in range(1, limit + 1)
    ]

    chunks = [timestamps[i:i + chunk_size] for i in range(0, len(timestamps), chunk_size)]

    connector = aiohttp.TCPConnector(limit=chunk_size)
    timeout = aiohttp.ClientTimeout(total=30)

    all_results = []

    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:

        # ── ДОБАВЛЕНО 3 (часть 1) ────────────────────────────────────
        # Один раз получаем последний раунд — нужен как точка отсчёта
        latest_round_id = await get_latest_round(session)
        if latest_round_id:
            print(f"Chainlink: последний раунд {latest_round_id}\n")
        else:
            print("Chainlink недоступен, price будет None\n")
            latest_round_id = 0
        # ─────────────────────────────────────────────────────────────

        for idx, chunk in enumerate(chunks):
            print(f"  → чанк {idx + 1}/{len(chunks)} ({len(chunk)} окон)...")
            tasks = [process_window(session, ts, latest_round_id) for ts in chunk]
            results = await asyncio.gather(*tasks)
            all_results.extend(r for r in results if r is not None)

    return all_results


async def main_async(limit: int = 10, chunk_size: int = 20) -> list[dict]:
    print(f"Ищем прошлые окна для: {BASE_SLUG} (параллельно, чанки по {chunk_size})\n")
    t0 = time.time()

    events = await get_past_windows(limit=limit, chunk_size=chunk_size)

    elapsed = time.time() - t0
    print(f"\nНайдено: {len(events)} маркетов за {elapsed:.1f} сек")

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(events, f, ensure_ascii=False, indent=2)

    print(f"Сохранено: {OUTPUT_FILE}")
    return events


def function():
    asyncio.run(main_async(limit=40, chunk_size=20))


if __name__ == "__main__":
    function()
