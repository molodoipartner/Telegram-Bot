import asyncio
import json
import time

from prediction_market.services.live_orderbook import (
    KalshiLiveOrderBook,
    LiveOrderBookState,
    PolymarketLiveOrderBook,
    Quote,
    parse_kalshi_outcome_spec,
)


def test_polymarket_book_updates_best_prices():
    token_id = "token-1"
    state = LiveOrderBookState(polymarket={token_id: Quote()})
    client = PolymarketLiveOrderBook([token_id], state)

    client._apply_message(
        {
            "event_type": "book",
            "asset_id": token_id,
            "bids": [
                {"price": "0.40", "size": "10"},
                {"price": "0.42", "size": "5"},
            ],
            "asks": [
                {"price": "0.45", "size": "5"},
                {"price": "0.44", "size": "8"},
            ],
        }
    )

    assert state.polymarket[token_id].bid == 0.42
    assert state.polymarket[token_id].ask == 0.44


def test_polymarket_requires_fresh_snapshot_for_every_token():
    token_ids = ["token-1", "token-2"]
    state = LiveOrderBookState(
        polymarket={token_id: Quote() for token_id in token_ids}
    )
    client = PolymarketLiveOrderBook(token_ids, state)
    client._ws = object()

    client._apply_message(
        {
            "event_type": "book",
            "asset_id": "token-1",
            "bids": [{"price": "0.40", "size": "10"}],
            "asks": [{"price": "0.45", "size": "10"}],
        }
    )
    assert not client.is_healthy()

    client._apply_message(
        {
            "event_type": "book",
            "asset_id": "token-2",
            "bids": [{"price": "0.50", "size": "10"}],
            "asks": [{"price": "0.55", "size": "10"}],
        }
    )
    client._ready_since = time.time() - 3

    assert client.is_healthy()


def test_polymarket_ignores_incremental_events_before_snapshot():
    token_id = "token-1"
    state = LiveOrderBookState(polymarket={token_id: Quote()})
    client = PolymarketLiveOrderBook([token_id], state)

    client._apply_message(
        {
            "event_type": "best_bid_ask",
            "asset_id": token_id,
            "best_bid": "0.40",
            "best_ask": "0.45",
        }
    )

    assert state.polymarket[token_id].bid is None
    assert state.polymarket[token_id].ask is None


def test_polymarket_empty_side_sentinels_are_not_tradeable_prices():
    token_id = "token-1"
    state = LiveOrderBookState(polymarket={token_id: Quote()})
    client = PolymarketLiveOrderBook([token_id], state)
    client._pending_snapshot_tokens.clear()

    client._apply_message(
        {
            "event_type": "price_change",
            "price_changes": [
                {
                    "asset_id": token_id,
                    "best_bid": "0",
                    "best_ask": "1",
                }
            ],
        }
    )

    assert state.polymarket[token_id].bid is None
    assert state.polymarket[token_id].ask is None


def test_polymarket_disconnect_clears_ready_status():
    token_id = "token-1"
    state = LiveOrderBookState(
        polymarket={token_id: Quote(bid=0.40, ask=0.45)}
    )
    client = PolymarketLiveOrderBook([token_id], state)
    client._ready = True
    client._ready_since = time.time() - 3
    client._pending_snapshot_tokens.clear()
    client._ws = object()

    assert client.is_healthy()
    client._mark_not_ready()
    assert not client.is_healthy()


def test_kalshi_delta_updates_yes_bid_and_ask():
    ticker = "KXTEST"
    state = LiveOrderBookState(kalshi={ticker: Quote()})
    client = KalshiLiveOrderBook.__new__(KalshiLiveOrderBook)
    client.state = state
    client._books = {ticker: {"yes": {}, "no": {}}}

    client._apply_snapshot(
        {
            "market_ticker": ticker,
            "yes_dollars_fp": [["0.40", "10"]],
            "no_dollars_fp": [["0.45", "12"]],
        }
    )
    assert state.kalshi[ticker].bid == 0.40
    assert state.kalshi[ticker].ask == 0.45
    first_update = state.kalshi[ticker].updated_at

    client._apply_delta(
        {
            "market_ticker": ticker,
            "side": "yes",
            "price_dollars": "0.42",
            "delta_fp": "7",
        }
    )
    assert state.kalshi[ticker].bid == 0.42
    assert state.kalshi[ticker].ask == 0.45
    assert state.kalshi[ticker].updated_at >= first_update

    client._apply_delta(
        {
            "market_ticker": ticker,
            "side": "no",
            "price_dollars": "0.45",
            "delta_fp": "-12",
        }
    )
    assert state.kalshi[ticker].ask is None


def test_kalshi_single_ticker_exposes_yes_and_no_outcomes():
    yes_key = "KXTEST:YES"
    no_key = "KXTEST:NO"
    state = LiveOrderBookState(
        kalshi={yes_key: Quote(), no_key: Quote()}
    )
    client = KalshiLiveOrderBook.__new__(KalshiLiveOrderBook)
    client.state = state
    client.outcome_specs = [
        (yes_key, "KXTEST", "yes"),
        (no_key, "KXTEST", "no"),
    ]
    client._books = {
        "KXTEST": {
            "yes": {},
            "no": {},
        }
    }

    client._apply_snapshot(
        {
            "market_ticker": "KXTEST",
            "yes_dollars_fp": [["0.40", "10"]],
            "no_dollars_fp": [["0.45", "12"]],
        }
    )

    assert state.kalshi[yes_key].bid == 0.40
    assert state.kalshi[yes_key].ask == 0.45
    assert state.kalshi[no_key].bid == 0.55
    assert state.kalshi[no_key].ask == 0.60


def test_parse_kalshi_outcome_spec_defaults_to_yes():
    assert parse_kalshi_outcome_spec("kxtest") == (
        "KXTEST",
        "KXTEST",
        "yes",
    )
    assert parse_kalshi_outcome_spec("kxtest:no") == (
        "KXTEST:NO",
        "KXTEST",
        "no",
    )


def test_kalshi_ignores_crossed_book_without_raising():
    ticker = "KXTEST"
    state = LiveOrderBookState(
        kalshi={ticker: Quote(bid=0.40, ask=0.45, updated_at=1)}
    )
    client = KalshiLiveOrderBook.__new__(KalshiLiveOrderBook)
    client.state = state
    client._books = {ticker: {"yes": {}, "no": {}}}

    client._apply_snapshot(
        {
            "market_ticker": ticker,
            "yes_dollars_fp": [["0.60", "10"]],
            "no_dollars_fp": [["0.50", "12"]],
        }
    )

    assert state.kalshi[ticker].bid == 0.40
    assert state.kalshi[ticker].ask == 0.45


def test_kalshi_accepts_locked_book():
    ticker = "KXTEST"
    state = LiveOrderBookState(kalshi={ticker: Quote()})
    client = KalshiLiveOrderBook.__new__(KalshiLiveOrderBook)
    client.state = state
    client._books = {ticker: {"yes": {}, "no": {}}}

    client._apply_snapshot(
        {
            "market_ticker": ticker,
            "yes_dollars_fp": [["0.60", "10"]],
            "no_dollars_fp": [["0.60", "12"]],
        }
    )

    assert state.kalshi[ticker].bid == 0.60
    assert state.kalshi[ticker].ask == 0.60


def test_kalshi_detects_sequence_gap_without_raising():
    client = KalshiLiveOrderBook.__new__(KalshiLiveOrderBook)
    client._last_sequence = None

    assert client._sequence_is_valid(10)
    assert client._sequence_is_valid(11)
    assert not client._sequence_is_valid(13)

    assert client._last_sequence == 13


def test_kalshi_requests_snapshot_without_reconnect():
    class FakeWebSocket:
        def __init__(self):
            self.messages = []

        async def send(self, message):
            self.messages.append(json.loads(message))

    client = KalshiLiveOrderBook.__new__(KalshiLiveOrderBook)
    client._snapshot_pending = False
    client._pending_snapshot_tickers = set()
    client._snapshot_requested_at = None
    client._ready = True
    client._ready_since = time.time()
    client._subscription_sid = 7
    client._next_command_id = 2
    client.market_tickers = ["KXTEST-A", "KXTEST-B"]
    ws = FakeWebSocket()

    asyncio.run(client._request_snapshot(ws, "test"))

    assert client._snapshot_pending
    assert not client._ready
    assert client._pending_snapshot_tickers == {"KXTEST-A", "KXTEST-B"}
    assert ws.messages == [
        {
            "id": 2,
            "cmd": "update_subscription",
            "params": {
                "sids": [7],
                "market_tickers": ["KXTEST-A", "KXTEST-B"],
                "action": "get_snapshot",
            },
        }
    ]


def test_kalshi_health_requires_current_stable_connection():
    ticker = "KXTEST"
    client = KalshiLiveOrderBook.__new__(KalshiLiveOrderBook)
    client._ready = True
    client._ready_since = time.time() - 3
    client._ws = object()
    client._subscription_sid = 7
    client._snapshot_pending = False
    client.market_tickers = [ticker]
    client.state = LiveOrderBookState(
        kalshi={ticker: Quote(bid=0.40, ask=0.45)}
    )

    assert client.is_healthy()

    client._snapshot_pending = True
    assert not client.is_healthy()


def test_kalshi_rejects_negative_resulting_level_size():
    ticker = "KXTEST"
    state = LiveOrderBookState(kalshi={ticker: Quote()})
    client = KalshiLiveOrderBook.__new__(KalshiLiveOrderBook)
    client.state = state
    client._books = {ticker: {"yes": {}, "no": {}}}

    assert not client._apply_delta(
        {
            "market_ticker": ticker,
            "side": "yes",
            "price_dollars": "0.42",
            "delta_fp": "-1",
        }
    )
    assert client._books[ticker]["yes"] == {}


def test_kalshi_applies_delta_after_that_markets_resync_snapshot():
    class FakeWebSocket:
        async def send(self, message):
            pass

    tickers = ["KXTEST-A", "KXTEST-B"]
    state = LiveOrderBookState(
        kalshi={ticker: Quote() for ticker in tickers}
    )
    client = KalshiLiveOrderBook.__new__(KalshiLiveOrderBook)
    client.state = state
    client._books = {
        ticker: {"yes": {}, "no": {}}
        for ticker in tickers
    }
    client._subscription_sid = 7
    client._last_sequence = None
    client._snapshot_pending = True
    client._pending_snapshot_tickers = set(tickers)
    client._snapshot_requested_at = time.time()
    client._ready = False
    client._ready_since = None

    async def run_messages():
        ws = FakeWebSocket()
        await client._handle_orderbook_message(
            ws,
            {
                "type": "orderbook_snapshot",
                "sid": 7,
                "seq": 10,
                "msg": {
                    "market_ticker": "KXTEST-A",
                    "yes_dollars_fp": [["0.40", "10"]],
                    "no_dollars_fp": [["0.45", "12"]],
                },
            },
        )
        await client._handle_orderbook_message(
            ws,
            {
                "type": "orderbook_delta",
                "sid": 7,
                "seq": 11,
                "msg": {
                    "market_ticker": "KXTEST-A",
                    "side": "yes",
                    "price_dollars": "0.42",
                    "delta_fp": "5",
                },
            },
        )

    asyncio.run(run_messages())

    assert state.kalshi["KXTEST-A"].bid == 0.42
    assert client._pending_snapshot_tickers == {"KXTEST-B"}


def test_kalshi_sequence_accepts_update_subscription_ok_message():
    client = KalshiLiveOrderBook.__new__(KalshiLiveOrderBook)
    client._last_sequence = 10

    assert client._sequence_is_valid(11)
    assert client._sequence_is_valid(12)
    assert client._last_sequence == 12
