from __future__ import annotations

import asyncio
import base64
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

import websockets
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding


POLYMARKET_WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
KALSHI_WS_URL = "wss://external-api-ws.kalshi.com/trade-api/ws/v2"
KALSHI_WS_PATH = "/trade-api/ws/v2"
POLYMARKET_READY_STABILITY_SECONDS = 2
KALSHI_READY_STABILITY_SECONDS = 2


@dataclass
class Quote:
    bid: float | None = None
    ask: float | None = None
    updated_at: float | None = None
    event_at: float | None = None


@dataclass
class LiveOrderBookState:
    polymarket: dict[str, Quote] = field(default_factory=dict)
    kalshi: dict[str, Quote] = field(default_factory=dict)


class PolymarketLiveOrderBook:
    def __init__(self, token_ids: list[str], state: LiveOrderBookState):
        self.token_ids = token_ids
        self.state = state
        self._closed = False
        self._ws = None
        self._pending_snapshot_tokens = set(self.token_ids)
        self._ready = False
        self._ready_since: float | None = None
        self._pong_received = asyncio.Event()

    async def run(self):
        retry = 0
        while not self._closed:
            try:
                await self._connect_and_listen()
                retry = 0
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if self._closed:
                    break
                self._mark_not_ready()
                retry += 1
                print(f"[PolyLiveWS] reconnect #{retry}: {error}")
                await asyncio.sleep(min(0.5 * retry, 5))

    async def _connect_and_listen(self):
        async with websockets.connect(
            POLYMARKET_WS_URL,
            ping_interval=None,
            open_timeout=10,
        ) as ws:
            self._ws = ws
            self._mark_not_ready()
            self._pending_snapshot_tokens = set(self.token_ids)
            await ws.send(
                json.dumps(
                    {
                        "assets_ids": self.token_ids,
                        "type": "market",
                        "custom_feature_enabled": True,
                    }
                )
            )
            print(f"[PolyLiveWS] connected: {len(self.token_ids)} tokens")
            listener = asyncio.create_task(self._listen(ws))
            heartbeat = asyncio.create_task(self._heartbeat(ws))
            try:
                done, pending = await asyncio.wait(
                    (listener, heartbeat),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in done:
                    task.result()
                raise ConnectionError("Polymarket WebSocket closed")
            finally:
                self._mark_not_ready()
                for task in (listener, heartbeat):
                    task.cancel()
                await asyncio.gather(
                    listener,
                    heartbeat,
                    return_exceptions=True,
                )
                self._ws = None

    async def _listen(self, ws):
        async for raw in ws:
            if raw == "PONG":
                self._pong_received.set()
                continue
            try:
                payload = json.loads(raw)
            except (TypeError, json.JSONDecodeError) as error:
                raise RuntimeError(
                    f"invalid Polymarket WS message: {error}"
                ) from error
            messages = payload if isinstance(payload, list) else [payload]
            for message in messages:
                if not isinstance(message, dict):
                    raise RuntimeError(
                        "invalid Polymarket WS event payload"
                    )
                self._apply_message(message)

    async def _heartbeat(self, ws):
        while True:
            self._pong_received.clear()
            await ws.send("PING")
            try:
                await asyncio.wait_for(
                    self._pong_received.wait(),
                    timeout=10,
                )
            except asyncio.TimeoutError as error:
                raise TimeoutError(
                    "Polymarket PONG was not received"
                ) from error
            await asyncio.sleep(10)

    def _apply_message(self, message: dict):
        event_type = message.get("event_type")
        now = time.time()

        if event_type == "book" or (
            not event_type and ("bids" in message or "asks" in message)
        ):
            token_id = str(message.get("asset_id", ""))
            if token_id not in self.state.polymarket:
                return
            bids = message.get("bids") or []
            asks = message.get("asks") or []
            self._store_quote(
                token_id,
                max(
                    (
                        float(level["price"])
                        for level in bids
                        if float(level.get("size", 0)) > 0
                    ),
                    default=None,
                ),
                min(
                    (
                        float(level["price"])
                        for level in asks
                        if float(level.get("size", 0)) > 0
                    ),
                    default=None,
                ),
                now,
            )
            self._pending_snapshot_tokens.discard(token_id)
            if not self._pending_snapshot_tokens:
                self._ready = True
                self._ready_since = now
            return

        if event_type == "price_change":
            for change in message.get("price_changes") or []:
                token_id = str(change.get("asset_id", ""))
                if (
                    token_id not in self.state.polymarket
                    or token_id in self._pending_snapshot_tokens
                ):
                    continue
                self._store_quote(
                    token_id,
                    _polymarket_bid(change.get("best_bid")),
                    _polymarket_ask(change.get("best_ask")),
                    now,
                )
            return

        if event_type == "best_bid_ask":
            token_id = str(message.get("asset_id", ""))
            if (
                token_id not in self.state.polymarket
                or token_id in self._pending_snapshot_tokens
            ):
                return
            self._store_quote(
                token_id,
                _polymarket_bid(message.get("best_bid")),
                _polymarket_ask(message.get("best_ask")),
                now,
            )

    async def close(self):
        self._closed = True
        self._mark_not_ready()
        if self._ws is not None:
            await self._ws.close()

    def _store_quote(
        self,
        token_id: str,
        bid: float | None,
        ask: float | None,
        now: float,
    ) -> None:
        if bid is not None and ask is not None and bid > ask:
            raise ValueError(
                f"Polymarket crossed order book for {token_id}: "
                f"bid={bid}, ask={ask}"
            )
        previous = self.state.polymarket[token_id]
        price_changed = previous.bid != bid or previous.ask != ask
        self.state.polymarket[token_id] = Quote(
            bid=bid,
            ask=ask,
            updated_at=now if price_changed else previous.updated_at,
            event_at=now,
        )

    def _mark_not_ready(self) -> None:
        self._ready = False
        self._ready_since = None

    def is_healthy(self) -> bool:
        return (
            self._ready
            and self._ready_since is not None
            and time.time() - self._ready_since
            >= POLYMARKET_READY_STABILITY_SECONDS
            and self._ws is not None
            and not self._pending_snapshot_tokens
            and all(
                quote.bid is not None
                and quote.ask is not None
                and 0 < quote.bid <= quote.ask < 1
                for quote in self.state.polymarket.values()
            )
        )


class KalshiLiveOrderBook:
    def __init__(
        self,
        market_tickers: list[str],
        api_key: str,
        api_secret: str,
        state: LiveOrderBookState,
    ):
        self.outcome_specs = [
            parse_kalshi_outcome_spec(value)
            for value in market_tickers
        ]
        self.market_tickers = list(
            dict.fromkeys(
                ticker
                for _, ticker, _ in self.outcome_specs
            )
        )
        self.api_key = api_key
        self.private_key = serialization.load_pem_private_key(
            api_secret.replace("\\n", "\n").encode("utf-8"),
            password=None,
        )
        self.state = state
        self._books = {
            ticker: {"yes": {}, "no": {}}
            for ticker in self.market_tickers
        }
        self._closed = False
        self._ws = None
        self._last_sequence: int | None = None
        self._subscription_sid: int | None = None
        self._next_command_id = 2
        self._snapshot_pending = False
        self._pending_snapshot_tickers: set[str] = set()
        self._snapshot_requested_at: float | None = None
        self._ready = False
        self._ready_since: float | None = None

    def _auth_headers(self) -> dict:
        timestamp = str(int(datetime.now().timestamp() * 1000))
        message = f"{timestamp}GET{KALSHI_WS_PATH}".encode("utf-8")
        signature = self.private_key.sign(
            message,
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=padding.PSS.DIGEST_LENGTH,
            ),
            hashes.SHA256(),
        )
        return {
            "KALSHI-ACCESS-KEY": self.api_key,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode(
                "utf-8"
            ),
            "KALSHI-ACCESS-TIMESTAMP": timestamp,
        }

    async def run(self):
        retry = 0
        while not self._closed:
            try:
                await self._connect_and_listen()
                retry = 0
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if self._closed:
                    break
                self._ready = False
                self._ready_since = None
                retry += 1
                print(f"[KalshiLiveWS] reconnect #{retry}: {error}")
                await asyncio.sleep(min(0.5 * retry, 5))

    async def _connect_and_listen(self):
        async with websockets.connect(
            KALSHI_WS_URL,
            additional_headers=self._auth_headers(),
            ping_interval=20,
            ping_timeout=10,
            open_timeout=10,
        ) as ws:
            self._ws = ws
            self._last_sequence = None
            self._subscription_sid = None
            self._snapshot_pending = True
            self._pending_snapshot_tickers = set(self.market_tickers)
            self._snapshot_requested_at = None
            self._ready = False
            self._ready_since = None
            await ws.send(
                json.dumps(
                    {
                        "id": 1,
                        "cmd": "subscribe",
                        "params": {
                            "channels": ["orderbook_delta"],
                            "market_tickers": self.market_tickers,
                            "use_yes_price": True,
                        },
                    }
                )
            )
            print(
                f"[KalshiLiveWS] connected: "
                f"{len(self.market_tickers)} markets"
            )
            try:
                async for raw in ws:
                    try:
                        message = json.loads(raw)
                    except (TypeError, json.JSONDecodeError) as error:
                        print(
                            "[KalshiLiveWS] malformed message ignored "
                            f"without reconnect: {error}"
                        )
                        continue

                    message_type = message.get("type")
                    payload = message.get("msg") or {}
                    if message_type == "error":
                        raise RuntimeError(
                            payload.get("msg", "Kalshi WS error")
                        )
                    if message_type == "subscribed":
                        self._subscription_sid = _optional_int(
                            payload.get("sid")
                        )
                        continue
                    if message_type == "ok":
                        message_sid = _optional_int(message.get("sid"))
                        if (
                            message_sid == self._subscription_sid
                            and message.get("seq") is not None
                            and not self._sequence_is_valid(
                                message.get("seq")
                            )
                        ):
                            await self._request_snapshot(
                                ws,
                                "sequence gap in subscription response",
                                force=True,
                            )
                        continue

                    try:
                        if message_type in {
                            "orderbook_snapshot",
                            "orderbook_delta",
                        }:
                            await self._handle_orderbook_message(ws, message)
                    except (KeyError, TypeError, ValueError) as error:
                        print(
                            "[KalshiLiveWS] invalid order book event "
                            f"ignored without reconnect: {error}"
                        )
                        await self._request_snapshot(
                            ws,
                            "invalid order book event",
                        )
            finally:
                self._ready = False
                self._ready_since = None
            self._ws = None

    async def _handle_orderbook_message(self, ws, message: dict) -> None:
        message_sid = _optional_int(message.get("sid"))
        if (
            self._subscription_sid is not None
            and message_sid != self._subscription_sid
        ):
            return

        message_type = message.get("type")
        payload = message.get("msg") or {}
        ticker = str(payload.get("market_ticker", "")).upper()
        sequence_valid = self._sequence_is_valid(message.get("seq"))
        if not sequence_valid:
            await self._request_snapshot(
                ws,
                "sequence gap",
                force=True,
            )
            if message_type == "orderbook_delta":
                return

        if message_type == "orderbook_snapshot":
            if not self._apply_snapshot(payload):
                await self._request_snapshot(
                    ws,
                    "invalid snapshot",
                    force=True,
                )
                return
            self._pending_snapshot_tickers.discard(ticker)
            if not self._pending_snapshot_tickers:
                self._snapshot_pending = False
                self._snapshot_requested_at = None
                self._ready = True
                self._ready_since = time.time()
            return

        # During resync, each market becomes usable immediately after its own
        # fresh snapshot. Deltas for already-synced markets must not be lost
        # while snapshots for the other markets are still pending.
        if ticker in self._pending_snapshot_tickers:
            return
        if not self._apply_delta(payload):
            await self._request_snapshot(
                ws,
                "invalid order book delta",
                force=True,
            )

    def _sequence_is_valid(self, sequence) -> bool:
        if sequence is None:
            return True
        sequence = int(sequence)
        valid = not (
            self._last_sequence is not None
            and sequence != self._last_sequence + 1
        )
        if not valid:
            print(
                "[KalshiLiveWS] sequence gap, requesting snapshot: "
                f"{self._last_sequence} -> {sequence}"
            )
        self._last_sequence = sequence
        return valid

    async def _request_snapshot(
        self,
        ws,
        reason: str,
        force: bool = False,
    ) -> None:
        if self._subscription_sid is None:
            return
        now = time.time()
        if (
            not force
            and self._snapshot_pending
            and self._snapshot_requested_at is not None
            and now - self._snapshot_requested_at < 10
        ):
            return

        self._ready = False
        self._ready_since = None
        self._snapshot_pending = True
        self._pending_snapshot_tickers = set(self.market_tickers)
        self._snapshot_requested_at = now
        command_id = self._next_command_id
        self._next_command_id += 1
        await ws.send(
            json.dumps(
                {
                    "id": command_id,
                    "cmd": "update_subscription",
                    "params": {
                        "sids": [self._subscription_sid],
                        "market_tickers": self.market_tickers,
                        "action": "get_snapshot",
                    },
                }
            )
        )
        print(
            "[KalshiLiveWS] snapshot requested without reconnect: "
            f"{reason}"
        )

    def _apply_snapshot(self, payload: dict) -> bool:
        ticker = str(payload.get("market_ticker", "")).upper()
        if ticker not in self._books:
            return True
        previous_book = self._books[ticker]
        self._books[ticker] = {
            "yes": _levels_to_dict(payload.get("yes_dollars_fp") or []),
            "no": _levels_to_dict(payload.get("no_dollars_fp") or []),
        }
        if not self._update_quote(ticker):
            self._books[ticker] = previous_book
            return False
        return True

    def _apply_delta(self, payload: dict) -> bool:
        ticker = str(payload.get("market_ticker", "")).upper()
        side = payload.get("side")
        if ticker not in self._books or side not in {"yes", "no"}:
            return True

        price = Decimal(str(payload["price_dollars"]))
        delta = Decimal(str(payload["delta_fp"]))
        levels = self._books[ticker][side]
        old_size = levels.get(price)
        new_size = levels.get(price, Decimal("0")) + delta
        if new_size < 0:
            return False
        if new_size == 0:
            levels.pop(price, None)
        else:
            levels[price] = new_size
        if not self._update_quote(ticker):
            if old_size is None:
                levels.pop(price, None)
            else:
                levels[price] = old_size
            return False
        return True

    def _update_quote(self, ticker: str) -> bool:
        book = self._books[ticker]
        yes_bid = max(book["yes"], default=None)
        yes_ask = min(book["no"], default=None)
        yes_bid_float = float(yes_bid) if yes_bid is not None else None
        yes_ask_float = float(yes_ask) if yes_ask is not None else None
        if (
            yes_bid_float is not None
            and yes_ask_float is not None
            and yes_bid_float > yes_ask_float
        ):
            return False

        now = time.time()
        outcome_specs = getattr(
            self,
            "outcome_specs",
            [(ticker, ticker, "yes")],
        )
        for state_key, base_ticker, side in outcome_specs:
            if base_ticker != ticker:
                continue
            if side == "yes":
                bid = yes_bid_float
                ask = yes_ask_float
            else:
                bid = (
                    round(1.0 - yes_ask_float, 4)
                    if yes_ask_float is not None
                    else None
                )
                ask = (
                    round(1.0 - yes_bid_float, 4)
                    if yes_bid_float is not None
                    else None
                )

            previous = self.state.kalshi[state_key]
            price_changed = previous.bid != bid or previous.ask != ask
            self.state.kalshi[state_key] = Quote(
                bid=bid,
                ask=ask,
                updated_at=now if price_changed else previous.updated_at,
                event_at=now,
            )
        return True

    async def close(self):
        self._closed = True
        self._ready = False
        self._ready_since = None
        if self._ws is not None:
            await self._ws.close()

    def is_healthy(self) -> bool:
        return (
            self._ready
            and self._ready_since is not None
            and time.time() - self._ready_since
            >= KALSHI_READY_STABILITY_SECONDS
            and self._ws is not None
            and self._subscription_sid is not None
            and not self._snapshot_pending
            and all(
                quote.bid is not None and quote.ask is not None
                for quote in self.state.kalshi.values()
            )
        )


class LiveMarketSession:
    def __init__(
        self,
        polymarket_token_ids: list[str],
        kalshi_market_tickers: list[str],
        kalshi_api_key: str,
        kalshi_api_secret: str,
    ):
        self.polymarket_token_ids = polymarket_token_ids
        self.kalshi_market_tickers = [
            parse_kalshi_outcome_spec(value)[0]
            for value in kalshi_market_tickers
        ]
        self.state = LiveOrderBookState(
            polymarket={
                token_id: Quote()
                for token_id in polymarket_token_ids
            },
            kalshi={
                state_key: Quote()
                for state_key in self.kalshi_market_tickers
            },
        )
        self.polymarket = PolymarketLiveOrderBook(
            polymarket_token_ids,
            self.state,
        )
        self.kalshi = KalshiLiveOrderBook(
            kalshi_market_tickers,
            kalshi_api_key,
            kalshi_api_secret,
            self.state,
        )
        self._tasks: list[asyncio.Task] = []

    async def start(self):
        self._tasks = [
            asyncio.create_task(self.polymarket.run()),
            asyncio.create_task(self.kalshi.run()),
        ]

    async def wait_for_quotes(self, timeout: float = 15):
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            quotes = (
                list(self.state.polymarket.values())
                + list(self.state.kalshi.values())
            )
            if all(quote.updated_at is not None for quote in quotes):
                return
            await asyncio.sleep(0.1)
        raise TimeoutError("WebSocket snapshots were not received in time")

    async def close(self):
        await asyncio.gather(
            self.polymarket.close(),
            self.kalshi.close(),
            return_exceptions=True,
        )
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []


def _levels_to_dict(
    levels: list[list[str]],
) -> dict[Decimal, Decimal]:
    return {
        Decimal(str(price)): Decimal(str(size))
        for price, size in levels
        if Decimal(str(size)) > 0
    }


def _optional_float(value) -> float | None:
    if value is None:
        return None
    return float(value)


def _polymarket_bid(value) -> float | None:
    price = _optional_float(value)
    if price is None or price <= 0:
        return None
    return price


def _polymarket_ask(value) -> float | None:
    price = _optional_float(value)
    if price is None or price >= 1:
        return None
    return price


def _optional_int(value) -> int | None:
    if value is None:
        return None
    return int(value)


def parse_kalshi_outcome_spec(
    value: str,
) -> tuple[str, str, str]:
    normalized = value.strip().upper()
    if ":" in normalized:
        ticker, side = normalized.rsplit(":", 1)
        if side not in {"YES", "NO"}:
            raise ValueError(
                f"Unsupported Kalshi outcome side: {side}"
            )
        return normalized, ticker, side.lower()
    return normalized, normalized, "yes"
