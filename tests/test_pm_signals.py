import time
from types import SimpleNamespace

from prediction_market.services.live_orderbook import (
    LiveOrderBookState,
    Quote,
)
from prediction_market.telegram_handlers.pm_watch import (
    VirtualPosition,
    are_markets_ready,
    calculate_live_differences,
    calculate_exit_opportunity,
    calculate_signal_opportunities,
    format_live_message,
    format_exit_signal_message,
    is_kalshi_ready,
    is_polymarket_ready,
)


def _session(
    poly_asks,
    kalshi_asks,
    poly_bids=(None, None),
    kalshi_bids=(None, None),
    kalshi_ready=True,
    polymarket_ready=True,
):
    poly_tokens = ["poly-1", "poly-2"]
    kalshi_tickers = ["kalshi-1", "kalshi-2"]
    return SimpleNamespace(
        polymarket_token_ids=poly_tokens,
        kalshi_market_tickers=kalshi_tickers,
        polymarket=SimpleNamespace(
            is_healthy=lambda: polymarket_ready
        ),
        kalshi=SimpleNamespace(is_healthy=lambda: kalshi_ready),
        state=LiveOrderBookState(
            polymarket={
                token: Quote(bid=bid, ask=ask)
                for token, bid, ask in zip(
                    poly_tokens,
                    poly_bids,
                    poly_asks,
                )
            },
            kalshi={
                ticker: Quote(bid=bid, ask=ask)
                for ticker, bid, ask in zip(
                    kalshi_tickers,
                    kalshi_bids,
                    kalshi_asks,
                )
            },
        ),
    )


def test_finds_both_cross_platform_ask_combinations():
    session = _session(
        poly_asks=(0.40, 0.55),
        kalshi_asks=(0.43, 0.57),
    )

    opportunities = calculate_signal_opportunities(
        session,
        minimum_edge_cents=2,
    )

    assert len(opportunities) == 2
    assert opportunities[0].key == (1, 2)
    assert round(opportunities[0].edge, 2) == 0.03
    assert opportunities[1].key == (2, 1)
    assert round(opportunities[1].edge, 2) == 0.02


def test_filters_opportunities_below_threshold():
    session = _session(
        poly_asks=(0.48, 0.52),
        kalshi_asks=(0.47, 0.53),
    )

    opportunities = calculate_signal_opportunities(
        session,
        minimum_edge_cents=2,
    )

    assert opportunities == []


def test_exit_uses_bids_for_opened_pair():
    session = _session(
        poly_asks=(0.40, 0.55),
        kalshi_asks=(0.43, 0.57),
        poly_bids=(0.43, 0.54),
        kalshi_bids=(0.42, 0.59),
    )
    position = VirtualPosition(
        poly_outcome=1,
        kalshi_outcome=2,
        poly_entry_ask=0.40,
        kalshi_entry_ask=0.57,
        entry_cost=0.97,
        entry_edge=0.03,
        opened_at=time.time() - 5,
    )

    opportunity = calculate_exit_opportunity(
        session,
        position,
        minimum_exit_edge_cents=2,
    )

    assert opportunity is not None
    assert opportunity.total_proceeds == 1.02
    assert round(opportunity.exit_edge, 2) == 0.02
    assert round(opportunity.virtual_pnl, 2) == 0.05


def test_exit_waits_until_bid_gap_reaches_threshold():
    session = _session(
        poly_asks=(0.40, 0.55),
        kalshi_asks=(0.43, 0.57),
        poly_bids=(0.38, 0.54),
        kalshi_bids=(0.42, 0.58),
    )
    position = VirtualPosition(
        poly_outcome=1,
        kalshi_outcome=2,
        poly_entry_ask=0.40,
        kalshi_entry_ask=0.57,
        entry_cost=0.97,
        entry_edge=0.03,
        opened_at=time.time() - 5,
    )

    assert calculate_exit_opportunity(
        session,
        position,
        minimum_exit_edge_cents=2,
    ) is None


def test_exit_report_contains_full_position_details():
    session = _session(
        poly_asks=(0.40, 0.55),
        kalshi_asks=(0.43, 0.57),
        poly_bids=(0.43, 0.54),
        kalshi_bids=(0.42, 0.59),
    )
    position = VirtualPosition(
        poly_outcome=1,
        kalshi_outcome=2,
        poly_entry_ask=0.40,
        kalshi_entry_ask=0.57,
        entry_cost=0.97,
        entry_edge=0.03,
        opened_at=time.time() - 5,
    )
    opportunity = calculate_exit_opportunity(
        session,
        position,
        minimum_exit_edge_cents=2,
    )

    message = format_exit_signal_message(session, position, opportunity)

    assert "Отчёт по виртуальной позиции" in message
    assert "Вход ASK: <b>40.00¢</b>" in message
    assert "Выход BID: <b>43.00¢</b>" in message
    assert "Итоговая виртуальная прибыль: <b>+5.00¢</b>" in message


def test_kalshi_ready_status_comes_from_live_client():
    assert is_kalshi_ready(
        _session((0.4, 0.5), (0.4, 0.5), kalshi_ready=True)
    )
    assert not is_kalshi_ready(
        _session((0.4, 0.5), (0.4, 0.5), kalshi_ready=False)
    )


def test_both_websockets_must_be_ready_for_trading():
    ready = _session((0.4, 0.5), (0.4, 0.5))
    poly_down = _session(
        (0.4, 0.5),
        (0.4, 0.5),
        polymarket_ready=False,
    )
    kalshi_down = _session(
        (0.4, 0.5),
        (0.4, 0.5),
        kalshi_ready=False,
    )

    assert is_polymarket_ready(ready)
    assert are_markets_ready(ready)
    assert not are_markets_ready(poly_down)
    assert not are_markets_ready(kalshi_down)


def test_live_message_contains_spreads_and_arbitrage_differences():
    session = _session(
        poly_asks=(0.40, 0.55),
        kalshi_asks=(0.43, 0.57),
        poly_bids=(0.38, 0.53),
        kalshi_bids=(0.41, 0.55),
    )

    differences = calculate_live_differences(session)
    message = format_live_message(session)

    assert round(differences[0][2], 2) == 0.03
    assert round(differences[0][3], 2) == -0.07
    assert "SPREAD <b>2.00¢</b>" in message
    assert "Перекрёстные арбитражные разницы" in message
    assert "Вход по ASK: <b>+3.00¢</b>" in message
    assert "Выход по BID сверх 100¢: <b>-7.00¢</b>" in message
