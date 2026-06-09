import json
import time
import asyncio
import aiohttp
from pathlib import Path
from datetime import datetime, timezone

BASE_SLUG = "eth-updown-5m"
WINDOW_SIZE = 5 * 60  # 300 секунд

GAMMA_API = "https://gamma-api.polymarket.com"
CLOB_API  = "https://clob.polymarket.com"

OUTPUT_FILE = Path(__file__).parent / "eth_updown_5m.json"


def iso_to_ts(iso: str) -> int:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return int(dt.timestamp())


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

    # Делим на чанки
    chunks = [timestamps[i:i + chunk_size] for i in range(0, len(timestamps), chunk_size)]

    connector = aiohttp.TCPConnector(limit=chunk_size)
    timeout = aiohttp.ClientTimeout(total=30)

    all_results = []

    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        for idx, chunk in enumerate(chunks):
            print(f"  → чанк {idx + 1}/{len(chunks)} ({len(chunk)} окон)...")
            tasks = [process_window(session, ts) for ts in chunk]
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