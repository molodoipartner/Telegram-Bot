import asyncio
import base64
import datetime
import json

import websockets
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

KALSHI_WS_URL = "wss://api.elections.kalshi.com/trade-api/ws/v2"
KALSHI_WS_PATH = "/trade-api/ws/v2"


class KalshiWSClient:
    def __init__(self, ticker: str, api_key: str, api_secret: str):
        self.ticker = ticker.upper()
        self.api_key = api_key
        self.private_key = serialization.load_pem_private_key(
            api_secret.encode("utf-8"),
            password=None,
            backend=default_backend()
        )
        self._ws = None
        self._yes_levels: dict[float, float] = {}
        self._no_levels: dict[float, float] = {}

    def _auth_headers(self) -> dict:
        timestamp = str(int(datetime.datetime.now().timestamp() * 1000))
        message = f"{timestamp}GET{KALSHI_WS_PATH}".encode("utf-8")
        signature = self.private_key.sign(
            message,
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
            hashes.SHA256()
        )
        return {
            "KALSHI-ACCESS-KEY": self.api_key,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode("utf-8"),
            "KALSHI-ACCESS-TIMESTAMP": timestamp,
        }

    async def connect(self, open_timeout: float = 10.0):
        self._ws = await websockets.connect(
            KALSHI_WS_URL,
            additional_headers=self._auth_headers(),
            ping_interval=20,
            ping_timeout=10,
            open_timeout=open_timeout,
        )
        await self._ws.send(json.dumps({
            "id": 1,
            "cmd": "subscribe",
            "params": {
                "channels": ["orderbook_delta"],
                "market_tickers": [self.ticker]
            }
        }))
        print(f"[KalshiWS] ✅ Соединение открыто: {self.ticker} [{datetime.datetime.now().strftime('%H:%M:%S')}]")

    def _print_book(self):
        print(f"[KalshiWS] 📖 Стакан [{datetime.datetime.now().strftime('%H:%M:%S.%f')[:-3]}]")
        print(f"  YES bids (цена -> кол-во):")
        for price in sorted(self._yes_levels.keys(), reverse=True):
            print(f"    {price:.1f}¢ -> {self._yes_levels[price]:.2f}")
        print(f"  NO bids (цена -> кол-во):")
        for price in sorted(self._no_levels.keys(), reverse=True):
            print(f"    {price:.1f}¢ -> {self._no_levels[price]:.2f}")

    def _prices_from_book(self) -> dict | None:
        if not self._yes_levels and not self._no_levels:
            return None
        yes_bid = max(self._yes_levels.keys()) if self._yes_levels else 0.0
        no_bid = max(self._no_levels.keys()) if self._no_levels else 0.0
        return {
            "yes_bid": yes_bid,
            "yes_ask": 100.0 - no_bid,
            "no_bid": no_bid,
            "no_ask": 100.0 - yes_bid,
            "title": self.ticker,
        }




    async def get_prices(self) -> dict | None:
        if self._ws is None:
            raise RuntimeError("Сначала вызови connect()")

        deadline = asyncio.get_event_loop().time() + 5

        while True:
            remaining = deadline - asyncio.get_event_loop().time()
            if remaining <= 0:
                raise TimeoutError("Snapshot не получен за 5 секунд")

            try:
                raw = await asyncio.wait_for(self._ws.recv(), timeout=remaining)
            except websockets.ConnectionClosed as e:
                print(f"[KalshiWS] CLOSED: {e}")
                return None

            msg = json.loads(raw)
            msg_type = msg.get("type")
            inner = msg.get("msg", {})

            if msg_type == "orderbook_snapshot":
                print("[KalshiWS] 📸 SNAPSHOT ПОЛУЧЕН")

                yes = inner.get("yes_dollars_fp", [])
                no = inner.get("no_dollars_fp", [])

                if not yes or not no:
                    print("[KalshiWS] ❌ Пустой стакан")
                    return None

                yes_bid = max(float(p[0]) for p in yes) * 100
                no_bid = max(float(p[0]) for p in no) * 100

                print(f"[KalshiWS] 🎯 YES BID: {yes_bid:.1f}¢")
                print(f"[KalshiWS] 🎯 NO  BID: {no_bid:.1f}¢")

                return {
                    "yes_bid": yes_bid,
                    "no_bid": no_bid,
                    "title": self.ticker,
                }

            else:
                print(f"[KalshiWS] ⏳ Ждём snapshot... ({msg_type})")



    async def close(self):
        if self._ws is not None:
            await self._ws.close()
            self._ws = None
            print(f"[KalshiWS] 🔌 Соединение закрыто [{datetime.datetime.now().strftime('%H:%M:%S')}]")