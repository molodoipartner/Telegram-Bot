from datetime import datetime, timezone

from prediction_market.services.equivalent_markets import (
    OutcomeReference,
    _KalshiBinaryCandidate,
    _KalshiMilestone,
    _PolymarketBinaryCandidate,
    _PolymarketCandidate,
    _build_binary_match,
    _find_binary_candidate_pairs,
    candidates_match,
    has_two_sided_quote,
    is_safe_generic_question,
    matches_time_filter,
    normalize_market_question,
    normalize_participant,
    split_match_title,
)


def _poly(league, outcomes):
    return _PolymarketCandidate(
        league=league,
        starts_at=datetime(2026, 6, 9, 2, tzinfo=timezone.utc),
        event_title="Test",
        event_id="1",
        market_id="2",
        condition_id="3",
        slug="test",
        outcomes=(
            OutcomeReference(outcomes[0], "token-a"),
            OutcomeReference(outcomes[1], "token-b"),
        ),
    )


def _kalshi(ticker, title, participants):
    return _KalshiMilestone(
        starts_at=datetime(2026, 6, 9, 2, tzinfo=timezone.utc),
        title=title,
        participants=participants,
        event_ticker=ticker,
    )


def test_normalize_participant_removes_noise():
    assert normalize_participant("Team Vitality Esports") == "vitality"


def test_split_match_title_handles_prefix_and_details():
    assert split_match_title(
        "LoL: Anyone's Legend vs Weibo Gaming (BO3) - LPL"
    ) == ("Anyone's Legend", "Weibo Gaming")


def test_matches_same_counter_strike_game():
    result = candidates_match(
        _poly(
            "cs2",
            ("Team Vitality", "FUT Esports"),
        ),
        _kalshi(
            "KXCS2GAME-26JUN08FUTVIT",
            "FUT Esports vs Team Vitality",
            ("FUT Esports", "Team Vitality"),
        ),
    )
    assert result is not None


def test_rejects_same_city_names_from_different_leagues():
    result = candidates_match(
        _poly(
            "cs2",
            ("Atlanta Dream", "Chicago Sky"),
        ),
        _kalshi(
            "KXMLBGAME-26JUN09ATLCWS",
            "Atlanta vs Chicago WS",
            ("Atlanta", "Chicago WS"),
        ),
    )
    assert result is None


def test_two_sided_quote_requires_real_bid_and_ask():
    assert has_two_sided_quote(0.35, 0.40, 10, 12)
    assert not has_two_sided_quote(0, 0.40, 10, 12)
    assert not has_two_sided_quote(0.35, 1, 10, 12)
    assert not has_two_sided_quote(0.35, 0.40, 0, 12)


def test_time_filter_separates_live_and_upcoming_events():
    now = datetime(2026, 6, 9, 12, tzinfo=timezone.utc)
    live_start = datetime(2026, 6, 9, 11, tzinfo=timezone.utc)
    upcoming_start = datetime(2026, 6, 9, 13, tzinfo=timezone.utc)

    assert matches_time_filter(live_start, "live", now)
    assert not matches_time_filter(upcoming_start, "live", now)
    assert matches_time_filter(upcoming_start, "upcoming", now)
    assert matches_time_filter(live_start, "all", now)


def test_generic_question_normalization_matches_punctuation():
    assert normalize_market_question(
        "Will Itamar Ben-Gvir be the next Prime Minister?"
    ) == normalize_market_question(
        "Will Itamar Ben Gvir be the next Prime Minister?"
    )


def test_generic_search_excludes_crypto_price_markets():
    assert not is_safe_generic_question(
        "Will Bitcoin be above $100,000?",
        "Crypto",
    )
    assert is_safe_generic_question(
        "Will Yair Lapid be the next Prime Minister of Israel?",
        "Elections",
    )


def test_exact_binary_pair_builds_yes_no_kalshi_specs():
    starts_at = datetime(2026, 6, 9, 2, tzinfo=timezone.utc)
    question = "Will Example Person win the election?"
    polymarket = _PolymarketBinaryCandidate(
        category="Politics",
        starts_at=starts_at,
        event_title=question,
        question=question,
        normalized_question=normalize_market_question(question),
        event_id="event",
        market_id="market",
        condition_id="condition",
        slug="example-election",
        outcomes=(
            OutcomeReference("Yes", "poly-yes"),
            OutcomeReference("No", "poly-no"),
        ),
        yes_bid=0.40,
        yes_ask=0.45,
    )
    kalshi = _KalshiBinaryCandidate(
        category="Elections",
        event_title=question,
        event_ticker="KXELECTION",
        market_ticker="KXELECTION-PERSON",
        question=question,
        normalized_question=normalize_market_question(question),
        yes_bid=0.42,
        yes_ask=0.46,
    )

    assert _find_binary_candidate_pairs(
        [polymarket],
        [kalshi],
    ) == [(polymarket, kalshi)]

    match = _build_binary_match(polymarket, kalshi)

    assert match.kalshi_outcomes[0].identifier == (
        "KXELECTION-PERSON:YES"
    )
    assert match.kalshi_outcomes[1].identifier == (
        "KXELECTION-PERSON:NO"
    )
    assert match.kalshi_outcomes[1].bid == 0.54
    assert match.kalshi_outcomes[1].ask == 0.58
