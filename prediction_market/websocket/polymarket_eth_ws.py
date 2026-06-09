import asyncio
import json
import websockets


class PolymarketCryptoPriceWS:

    def __init__(self, symbol: str):
        self.ws = None
        self.symbol = symbol.lower()
        self.instrument: float | None = None
        self._listen_task: asyncio.Task | None = None
        self._connected = asyncio.Event()

    async def connect(self):
        self.ws = await websockets.connect(
            "wss://ws-live-data.polymarket.com"
        )

        await self.ws.send(json.dumps({
            "action": "subscribe",
            "subscriptions": [
                {
                    "topic": "crypto_prices_chainlink",
                    "type": "*",
                    "filters": ""
                }
            ]
        }))

        print(f"[RTDS] ✅ Connected ({self.symbol})")

        # Запускаем фоновый листенер сразу после коннекта
        self._listen_task = asyncio.create_task(self._listen_loop())

    async def _listen_loop(self):
        """Фоновый цикл: слушает все пуши и обновляет self.instrument."""
        try:
            async for raw in self.ws:

  
                if not raw or not raw.strip():
                    continue
                
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue

                payload = msg.get("payload")
                if not payload:
                    continue

                if payload.get("symbol") != self.symbol:
                    continue

                if "data" in payload:
                    price = float(payload["data"][-1]["value"])
                else:
                    price_raw = payload.get("value")
                    if price_raw is None:
                        continue
                    price = float(price_raw)

                self.instrument = price
                self._connected.set()  # сигналим, что первый пуш получен

        except websockets.ConnectionClosed:
            print(f"[RTDS] ⚠️ Connection closed ({self.symbol})")
        except asyncio.CancelledError:
            pass

    async def get_price(self, timeout: float = 5.0) -> float:
        """
        Возвращает последнее закешированное значение self.instrument.
        Ждёт первого пуша если ещё не было данных.
        """
        try:
            await asyncio.wait_for(self._connected.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            raise TimeoutError(f"[RTDS] No price received for {self.symbol} within {timeout}s")

        return self.instrument

    async def close(self):
        if self._listen_task:
            self._listen_task.cancel()
            await asyncio.gather(self._listen_task, return_exceptions=True)
            self._listen_task = None

        if self.ws:
            await self.ws.close()
            self.ws = None
            print(f"[RTDS] 🔌 Closed ({self.symbol})")