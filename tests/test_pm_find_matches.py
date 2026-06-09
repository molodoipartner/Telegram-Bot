from datetime import datetime, timedelta, timezone

from prediction_market.services.equivalent_markets import (
    EquivalentMarket,
    OutcomeReference,
)
from prediction_market.telegram_handlers.pm_find_matches import (
    build_kalshi_url,
    format_match,
    parse_search_args,
)


def test_build_kalshi_url_includes_series_and_event_tickers():
    assert build_kalshi_url(
        "KXCS2GAME-26JUN081300LGCM80"
    ) == (
        "https://kalshi.com/markets/"
        "kxcs2game/kxcs2game-26jun081300lgcm80"
    )


def test_build_kalshi_url_works_for_other_market_series():
    assert build_kalshi_url(
        "KXLOLGAME-26MAY231200LOSVKS"
    ) == (
        "https://kalshi.com/markets/"
        "kxlolgame/kxlolgame-26may231200losvks"
    )


def test_parse_search_args_accepts_limit_and_mode_in_any_order():
    assert parse_search_args(["10", "live"]) == (10, "live")
    assert parse_search_args(["upcoming", "20"]) == (20, "upcoming")
    assert parse_search_args([]) == (5, "all")


def test_compact_match_contains_only_summary_links_and_watch_command():
    match = EquivalentMarket(
        confidence=0.95,
        league="cs2",
        starts_at=datetime.now(timezone.utc) + timedelta(hours=1),
        polymarket_event_title="Alpha vs Beta",
        polymarket_event_id="event-id",
        polymarket_market_id="market-id",
        polymarket_condition_id="condition-id",
        polymarket_slug="alpha-vs-beta",
        polymarket_outcomes=(
            OutcomeReference("Alpha", "poly-token-1", 0.40, 0.42),
            OutcomeReference("Beta", "poly-token-2", 0.57, 0.59),
        ),
        kalshi_event_title="Alpha vs Beta",
        kalshi_event_ticker="KXCS2GAME-TEST",
        kalshi_outcomes=(
            OutcomeReference("Alpha", "kalshi-1", 0.40, 0.42),
            OutcomeReference("Beta", "kalshi-2", 0.57, 0.59),
        ),
    )

    message = format_match(match, 1)

    assert "Alpha vs Beta" in message
    assert "UPCOMING" in message
    assert 'href="https://polymarket.com/event/alpha-vs-beta"' in message
    assert 'href="https://kalshi.com/markets/kxcs2game/kxcs2game-test"' in message
    assert (
        "/pm_watch poly-token-1 poly-token-2 kalshi-1 kalshi-2"
        in message
    )
    assert "Event ID" not in message
    assert "BID" not in message
