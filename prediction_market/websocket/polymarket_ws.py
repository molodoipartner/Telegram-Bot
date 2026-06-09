import asyncio
import json
import websockets


class PolymarketWSClient:
    def __init__(self, token_id: str):
        self.token_id = token_id
        self._ws = None
        self.bid: float | None = None
        self.ask: float | None = None
        self._connected = asyncio.Event()
        self._listen_task: asyncio.Task | None = None
        self._closed = False  # флаг явного закрытия

    async def connect(self):
        self._closed = False
        await self._do_connect()
        self._listen_task = asyncio.create_task(self._listen_loop())

    async def _do_connect(self):
        self._ws = await websockets.connect(
            "wss://ws-subscriptions-clob.polymarket.com/ws/market"
        )
        await self._ws.send(json.dumps({
            "type": "market",
            "assets_ids": [self.token_id],
            "custom_feature_enabled": True
        }))
        print(f"[PolyWS] ✅ Connected: {self.token_id}")

    async def _listen_loop(self):
        while not self._closed:
            try:
                async for raw in self._ws:
                    msg = json.loads(raw)

                    if isinstance(msg, list):
                        msg = msg[0]

                    event_type = msg.get("event_type")

                    if event_type == "book" or (not event_type and ("bids" in msg or "asks" in msg)):
                        bids = msg.get("bids") or []
                        asks = msg.get("asks") or []

                        best_bid = max((float(b["price"]) for b in bids), default=None)
                        best_ask = min((float(a["price"]) for a in asks), default=None)

                        if best_bid is not None:
                            self.bid = best_bid * 100
                        if best_ask is not None:
                            self.ask = best_ask * 100

                        self._connected.set()

                    elif event_type == "price_change":
                        changes = msg.get("price_changes") or []
                        for change in changes:
                            if change.get("asset_id") == self.token_id:
                                best_bid = change.get("best_bid")
                                best_ask = change.get("best_ask")

                                if best_bid is not None:
                                    self.bid = float(best_bid) * 100
                                if best_ask is not None:
                                    self.ask = float(best_ask) * 100

                                self._connected.set()
                                break

            except websockets.ConnectionClosed:
                if self._closed:
                    break
                print("[PolyWS] ⚠️ Connection closed, reconnecting...")

            except asyncio.CancelledError:
                break

            except Exception as e:
                if self._closed:
                    break
                print(f"[PolyWS] ❌ Error: {e}, reconnecting...")

            # ── Переподключение ───────────────────────────────
            if self._closed:
                break

            self._connected.clear()  # сбрасываем, пока не получим новый снапшот
            retry = 1
            while not self._closed:
                try:
                    await self._do_connect()
                    print(f"[PolyWS] 🔄 Reconnected after {retry} attempt(s)")
                    break
                except Exception as e:
                    print(f"[PolyWS] 🔁 Retry #{retry} failed: {e}")
                    retry += 1
                    await asyncio.sleep(min(retry * 0.5, 5))  # backoff до 5 сек
            # ─────────────────────────────────────────────────

    async def get_prices(self, timeout: float = 5.0) -> dict | None:
        try:
            await asyncio.wait_for(self._connected.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            raise TimeoutError(f"[PolyWS] Snapshot не получен за {timeout}с")

        return {"bid": self.bid, "ask": self.ask}

    async def close(self):
        self._closed = True  # останавливаем loop до отмены таска

        if self._listen_task:
            self._listen_task.cancel()
            await asyncio.gather(self._listen_task, return_exceptions=True)
            self._listen_task = None

        if self._ws:
            await self._ws.close()
            self._ws = None
            print("[PolyWS] 🔌 Closed")