from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Iterable

import requests


POLYMARKET_GAMMA_URL = "https://gamma-api.polymarket.com"
KALSHI_API_URL = "https://external-api.kalshi.com/trade-api/v2"
REQUEST_TIMEOUT = 20
MAX_MATCHES = 20
SEARCH_MODES = {"all", "live", "upcoming"}
DISCOVERY_CACHE_SECONDS = 120
GENERIC_POLYMARKET_PAGES = 3
GENERIC_KALSHI_PAGES = 3

# Polymarket sport code -> accepted Kalshi event ticker prefixes.
SUPPORTED_LEAGUES = {
    "wnba": ("KXWNBA",),
    "nba": ("KXNBA",),
    "mlb": ("KXMLB",),
    "nfl": ("KXNFL",),
    "nhl": ("KXNHL",),
    "ufc": ("KXUFC",),
    "epl": ("KXEPL",),
    "ucl": ("KXUCL",),
    "cs2": ("KXCS2",),
    "lol": ("KXLOL",),
    "val": ("KXVALORANT",),
    "dota2": ("KXDOTA",),
    "ow": ("KXOW",),
}

MATCH_EVENT_WORDS = ("GAME", "MATCH", "FIGHT")
TITLE_SEPARATORS = (" vs. ", " vs ", " at ", " @ ", " x ")
NORMALIZATION_STOP_WORDS = {
    "cf",
    "club",
    "e",
    "esports",
    "fc",
    "gaming",
    "sc",
    "team",
    "the",
}
EXCLUDED_GENERIC_TERMS = {
    "bitcoin",
    "btc",
    "dogecoin",
    "ethereum",
    "eth",
    "solana",
    "xrp",
}

_DISCOVERY_CACHE: dict[str, tuple[float, list]] = {}
_DISCOVERY_CACHE_LOCK = threading.Lock()


@dataclass(frozen=True)
class OutcomeReference:
    name: str
    identifier: str
    bid: float | None = None
    ask: float | None = None


@dataclass(frozen=True)
class EquivalentMarket:
    confidence: float
    league: str
    starts_at: datetime
    polymarket_event_title: str
    polymarket_event_id: str
    polymarket_market_id: str
    polymarket_condition_id: str
    polymarket_slug: str
    polymarket_outcomes: tuple[OutcomeReference, OutcomeReference]
    kalshi_event_title: str
    kalshi_event_ticker: str
    kalshi_outcomes: tuple[OutcomeReference, OutcomeReference]


@dataclass(frozen=True)
class _PolymarketCandidate:
    league: str
    starts_at: datetime
    event_title: str
    event_id: str
    market_id: str
    condition_id: str
    slug: str
    outcomes: tuple[OutcomeReference, OutcomeReference]


@dataclass(frozen=True)
class _KalshiMilestone:
    starts_at: datetime
    title: str
    participants: tuple[str, str]
    event_ticker: str


@dataclass(frozen=True)
class _PolymarketBinaryCandidate:
    category: str
    starts_at: datetime
    event_title: str
    question: str
    normalized_question: str
    event_id: str
    market_id: str
    condition_id: str
    slug: str
    outcomes: tuple[OutcomeReference, OutcomeReference]
    yes_bid: float
    yes_ask: float


@dataclass(frozen=True)
class _KalshiBinaryCandidate:
    category: str
    event_title: str
    event_ticker: str
    market_ticker: str
    question: str
    normalized_question: str
    yes_bid: float
    yes_ask: float


def _parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _parse_json_list(value) -> list:
    if isinstance(value, list):
        return value
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return []
    return parsed if isinstance(parsed, list) else []


def normalize_participant(value: str) -> str:
    normalized = value.lower().replace("&", " and ")
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
    return " ".join(
        word
        for word in normalized.split()
        if word not in NORMALIZATION_STOP_WORDS
    )


def normalize_market_question(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.lower())
    normalized = "".join(
        character
        for character in normalized
        if not unicodedata.combining(character)
    )
    normalized = normalized.replace("u.s.", "us")
    normalized = normalized.replace("united states", "us")
    normalized = re.sub(r"\*+", "", normalized)
    normalized = re.sub(r"[^a-z0-9%]+", " ", normalized)
    return " ".join(normalized.split())


def is_safe_generic_question(question: str, category: str = "") -> bool:
    normalized = normalize_market_question(question)
    words = set(normalized.split())
    if words & EXCLUDED_GENERIC_TERMS:
        return False
    return "crypto" not in category.lower()


def participant_similarity(left: str, right: str) -> float:
    left_normalized = normalize_participant(left)
    right_normalized = normalize_participant(right)
    if not left_normalized or not right_normalized:
        return 0.0

    left_words = set(left_normalized.split())
    right_words = set(right_normalized.split())
    sequence_score = SequenceMatcher(
        None,
        left_normalized,
        right_normalized,
    ).ratio()

    if left_words <= right_words or right_words <= left_words:
        return max(sequence_score, 0.82)

    union = left_words | right_words
    word_score = len(left_words & right_words) / len(union)
    return max(sequence_score, word_score)


def split_match_title(title: str) -> tuple[str, str] | None:
    cleaned = re.sub(r"^[A-Za-z0-9 ]+:\s*", "", title).strip()
    cleaned = re.sub(r"\s*\([^)]*\).*$", "", cleaned).strip()

    lower_cleaned = cleaned.lower()
    for separator in TITLE_SEPARATORS:
        index = lower_cleaned.find(separator)
        if index == -1:
            continue
        left = cleaned[:index].strip()
        right = cleaned[index + len(separator):].strip()
        if left and right:
            return left, right
    return None


def _best_outcome_alignment(
    left: tuple[str, str],
    right: tuple[str, str],
) -> tuple[float, float, bool]:
    direct = (
        participant_similarity(left[0], right[0]),
        participant_similarity(left[1], right[1]),
    )
    swapped = (
        participant_similarity(left[0], right[1]),
        participant_similarity(left[1], right[0]),
    )

    if min(swapped) > min(direct):
        return sum(swapped) / 2, min(swapped), True
    return sum(direct) / 2, min(direct), False


def leagues_are_compatible(league: str, event_ticker: str) -> bool:
    prefixes = SUPPORTED_LEAGUES.get(league, ())
    return event_ticker.startswith(prefixes)


def candidates_match(
    polymarket: _PolymarketCandidate,
    kalshi: _KalshiMilestone,
) -> tuple[float, bool] | None:
    if not leagues_are_compatible(polymarket.league, kalshi.event_ticker):
        return None

    time_difference = abs(
        (polymarket.starts_at - kalshi.starts_at).total_seconds()
    )
    if time_difference > timedelta(hours=18).total_seconds():
        return None

    poly_names = (
        polymarket.outcomes[0].name,
        polymarket.outcomes[1].name,
    )
    average, minimum, swapped = _best_outcome_alignment(
        poly_names,
        kalshi.participants,
    )
    if minimum < 0.68 or average < 0.72:
        return None
    return average, swapped


def _request_json(url: str, params: dict | None = None):
    response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()


def _cached_discovery(key: str, loader):
    now = time.monotonic()
    with _DISCOVERY_CACHE_LOCK:
        cached = _DISCOVERY_CACHE.get(key)
        if cached and now - cached[0] < DISCOVERY_CACHE_SECONDS:
            return cached[1]

    value = loader()
    with _DISCOVERY_CACHE_LOCK:
        _DISCOVERY_CACHE[key] = (time.monotonic(), value)
    return value


def _fetch_polymarket_series_ids() -> dict[str, str]:
    sports = _request_json(f"{POLYMARKET_GAMMA_URL}/sports")
    return {
        item["sport"]: str(item["series"])
        for item in sports
        if item.get("sport") in SUPPORTED_LEAGUES and item.get("series")
    }


def _fetch_polymarket_series(
    league: str,
    series_id: str,
    mode: str,
    now: datetime,
) -> list[_PolymarketCandidate]:
    candidates = []
    earliest_start = datetime.now(timezone.utc) - timedelta(hours=12)
    offset = 0

    while True:
        events = _request_json(
            f"{POLYMARKET_GAMMA_URL}/events",
            params={
                "series_id": series_id,
                "active": "true",
                "closed": "false",
                "limit": 100,
                "offset": offset,
                "order": "end_date",
                "ascending": "true",
            },
        )

        for event in events:
            for market in event.get("markets", []):
                if market.get("sportsMarketType") != "moneyline":
                    continue
                if not market.get("active") or market.get("closed"):
                    continue
                if not market.get("acceptingOrders", True):
                    continue

                outcomes = _parse_json_list(market.get("outcomes"))
                token_ids = _parse_json_list(market.get("clobTokenIds"))
                if len(outcomes) != 2 or len(token_ids) != 2:
                    continue
                if {str(outcome).lower() for outcome in outcomes} == {"yes", "no"}:
                    continue

                try:
                    starts_at = _parse_datetime(
                        market.get("endDate") or event["endDate"]
                    )
                except (KeyError, TypeError, ValueError):
                    continue
                if starts_at < earliest_start:
                    continue
                if not matches_time_filter(starts_at, mode, now):
                    continue

                candidates.append(
                    _PolymarketCandidate(
                        league=league,
                        starts_at=starts_at,
                        event_title=event.get(
                            "title",
                            market.get("question", ""),
                        ),
                        event_id=str(event.get("id", "")),
                        market_id=str(market.get("id", "")),
                        condition_id=str(market.get("conditionId", "")),
                        slug=event.get("slug") or market.get("slug", ""),
                        outcomes=(
                            OutcomeReference(
                                str(outcomes[0]),
                                str(token_ids[0]),
                            ),
                            OutcomeReference(
                                str(outcomes[1]),
                                str(token_ids[1]),
                            ),
                        ),
                    )
                )
        if len(events) < 100:
            break
        offset += 100
    return candidates


def fetch_polymarket_candidates(
    mode: str = "all",
) -> list[_PolymarketCandidate]:
    def loader():
        series_ids = _fetch_polymarket_series_ids()
        candidates = []
        now = datetime.now(timezone.utc)

        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = {
                executor.submit(
                    _fetch_polymarket_series,
                    league,
                    series_id,
                    mode,
                    now,
                ): league
                for league, series_id in series_ids.items()
            }
            for future in as_completed(futures):
                try:
                    candidates.extend(future.result())
                except requests.RequestException:
                    continue
        return candidates

    return _cached_discovery(
        f"polymarket_sports:{mode}",
        loader,
    )


def _pick_primary_event_ticker(tickers: Iterable[str]) -> str | None:
    for ticker in tickers:
        if any(word in ticker for word in MATCH_EVENT_WORDS):
            return ticker
    return None


def fetch_kalshi_milestones(
    mode: str = "all",
) -> list[_KalshiMilestone]:
    def loader():
        minimum_date = datetime.now(timezone.utc) - timedelta(hours=12)
        maximum_date = datetime.now(timezone.utc) + timedelta(days=90)
        milestones = []

        for category in ("Sports", "Esports"):
            cursor = None
            while True:
                params = {
                    "limit": 500,
                    "minimum_start_date": minimum_date.isoformat().replace(
                        "+00:00",
                        "Z",
                    ),
                    "category": category,
                }
                if cursor:
                    params["cursor"] = cursor

                payload = _request_json(
                    f"{KALSHI_API_URL}/milestones",
                    params=params,
                )
                for item in payload.get("milestones", []):
                    participants = split_match_title(
                        item.get("title", "")
                    )
                    event_ticker = _pick_primary_event_ticker(
                        item.get("primary_event_tickers", [])
                    )
                    if not participants or not event_ticker:
                        continue
                    try:
                        starts_at = _parse_datetime(
                            item["start_date"]
                        )
                    except (KeyError, TypeError, ValueError):
                        continue
                    if starts_at > maximum_date:
                        continue
                    if not matches_time_filter(starts_at, mode):
                        continue
                    milestones.append(
                        _KalshiMilestone(
                            starts_at=starts_at,
                            title=item.get("title", ""),
                            participants=participants,
                            event_ticker=event_ticker,
                        )
                    )

                cursor = payload.get("cursor")
                if not cursor:
                    break
        return milestones

    return _cached_discovery(
        f"kalshi_sports:{mode}",
        loader,
    )


def _parse_optional_datetime(*values) -> datetime | None:
    for value in values:
        if not value:
            continue
        try:
            return _parse_datetime(str(value))
        except ValueError:
            continue
    return None


def _load_polymarket_binary_candidates() -> list[
    _PolymarketBinaryCandidate
]:
    candidates = []
    seen_markets = set()

    for page in range(GENERIC_POLYMARKET_PAGES):
        events = _request_json(
            f"{POLYMARKET_GAMMA_URL}/events",
            params={
                "active": "true",
                "closed": "false",
                "limit": 100,
                "offset": page * 100,
                "order": "volume24hr",
                "ascending": "false",
            },
        )
        if not events:
            break

        for event in events:
            tags = [
                str(tag.get("label", ""))
                for tag in event.get("tags", [])
                if tag.get("label")
            ]
            category = tags[0] if tags else "General"
            for market in event.get("markets", []):
                market_id = str(market.get("id", ""))
                if not market_id or market_id in seen_markets:
                    continue
                if (
                    not market.get("active")
                    or market.get("closed")
                    or not market.get("acceptingOrders", True)
                    or not market.get("enableOrderBook", True)
                ):
                    continue

                outcomes = _parse_json_list(market.get("outcomes"))
                token_ids = _parse_json_list(market.get("clobTokenIds"))
                if (
                    [str(outcome).lower() for outcome in outcomes]
                    != ["yes", "no"]
                    or len(token_ids) != 2
                ):
                    continue

                question = str(market.get("question", "")).strip()
                if not question or not is_safe_generic_question(
                    question,
                    category,
                ):
                    continue

                bid = _price(market.get("bestBid"))
                ask = _price(market.get("bestAsk"))
                if not has_two_sided_quote(bid, ask):
                    continue

                starts_at = _parse_optional_datetime(
                    market.get("gameStartTime"),
                    event.get("gameStartTime"),
                    event.get("startDate"),
                    market.get("startDate"),
                )
                if starts_at is None:
                    continue

                seen_markets.add(market_id)
                candidates.append(
                    _PolymarketBinaryCandidate(
                        category=category,
                        starts_at=starts_at,
                        event_title=str(
                            event.get("title") or question
                        ),
                        question=question,
                        normalized_question=normalize_market_question(
                            question
                        ),
                        event_id=str(event.get("id", "")),
                        market_id=market_id,
                        condition_id=str(
                            market.get("conditionId", "")
                        ),
                        slug=str(
                            event.get("slug")
                            or market.get("slug", "")
                        ),
                        outcomes=(
                            OutcomeReference(
                                "Yes",
                                str(token_ids[0]),
                            ),
                            OutcomeReference(
                                "No",
                                str(token_ids[1]),
                            ),
                        ),
                        yes_bid=bid,
                        yes_ask=ask,
                    )
                )

        if len(events) < 100:
            break
    return candidates


def fetch_polymarket_binary_candidates(
    mode: str,
) -> list[_PolymarketBinaryCandidate]:
    candidates = _cached_discovery(
        "polymarket_binary",
        _load_polymarket_binary_candidates,
    )
    now = datetime.now(timezone.utc)
    return [
        candidate
        for candidate in candidates
        if matches_time_filter(candidate.starts_at, mode, now)
    ]


def _load_kalshi_binary_candidates() -> list[
    _KalshiBinaryCandidate
]:
    candidates = []
    cursor = None

    for _ in range(GENERIC_KALSHI_PAGES):
        params = {
            "status": "open",
            "with_nested_markets": "true",
            "limit": 200,
        }
        if cursor:
            params["cursor"] = cursor
        payload = _request_json(
            f"{KALSHI_API_URL}/events",
            params=params,
        )

        for event in payload.get("events", []):
            category = str(event.get("category") or "General")
            for market in event.get("markets", []):
                if market.get("status") != "active":
                    continue
                question = str(market.get("title", "")).strip()
                if not question or not is_safe_generic_question(
                    question,
                    category,
                ):
                    continue

                bid = _price(market.get("yes_bid_dollars"))
                ask = _price(market.get("yes_ask_dollars"))
                bid_size = _price(market.get("yes_bid_size_fp"))
                ask_size = _price(market.get("yes_ask_size_fp"))
                if not has_two_sided_quote(
                    bid,
                    ask,
                    bid_size,
                    ask_size,
                ):
                    continue

                candidates.append(
                    _KalshiBinaryCandidate(
                        category=category,
                        event_title=str(
                            event.get("title") or question
                        ),
                        event_ticker=str(
                            event.get("event_ticker", "")
                        ),
                        market_ticker=str(market.get("ticker", "")),
                        question=question,
                        normalized_question=normalize_market_question(
                            question
                        ),
                        yes_bid=bid,
                        yes_ask=ask,
                    )
                )

        cursor = payload.get("cursor")
        if not cursor:
            break
    return candidates


def fetch_kalshi_binary_candidates() -> list[
    _KalshiBinaryCandidate
]:
    return _cached_discovery(
        "kalshi_binary",
        _load_kalshi_binary_candidates,
    )


def _price(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def has_two_sided_quote(
    bid: float | None,
    ask: float | None,
    bid_size: float | None = None,
    ask_size: float | None = None,
) -> bool:
    if bid is None or ask is None:
        return False
    if bid <= 0 or ask >= 1 or bid >= ask:
        return False
    if bid_size is not None and bid_size <= 0:
        return False
    if ask_size is not None and ask_size <= 0:
        return False
    return True


def matches_time_filter(
    starts_at: datetime,
    mode: str,
    now: datetime | None = None,
) -> bool:
    if mode not in SEARCH_MODES:
        raise ValueError(f"unsupported search mode: {mode}")
    if mode == "all":
        return True

    current_time = now or datetime.now(timezone.utc)
    is_live = starts_at <= current_time
    return is_live if mode == "live" else not is_live


def _best_book_price(levels: list[dict], side: str) -> float | None:
    prices = [
        _price(level.get("price"))
        for level in levels
        if _price(level.get("size")) and _price(level.get("size")) > 0
    ]
    prices = [price for price in prices if price is not None]
    if not prices:
        return None
    return max(prices) if side == "bid" else min(prices)


def _fetch_polymarket_outcomes(
    outcomes: tuple[OutcomeReference, OutcomeReference],
) -> tuple[OutcomeReference, OutcomeReference] | None:
    quoted_outcomes = []
    for outcome in outcomes:
        book = _request_json(
            "https://clob.polymarket.com/book",
            params={"token_id": outcome.identifier},
        )
        bid = _best_book_price(book.get("bids", []), "bid")
        ask = _best_book_price(book.get("asks", []), "ask")
        if not has_two_sided_quote(bid, ask):
            return None
        quoted_outcomes.append(
            OutcomeReference(
                name=outcome.name,
                identifier=outcome.identifier,
                bid=bid,
                ask=ask,
            )
        )
    return quoted_outcomes[0], quoted_outcomes[1]


def _build_match(
    polymarket: _PolymarketCandidate,
    milestone: _KalshiMilestone,
    confidence: float,
) -> EquivalentMarket | None:
    payload = _request_json(
        f"{KALSHI_API_URL}/events/{milestone.event_ticker}",
        params={"with_nested_markets": "true"},
    )
    event = payload.get("event", {})
    if event.get("category") not in {"Sports", "Esports"}:
        return None

    active_markets = [
        market
        for market in event.get("markets", [])
        if market.get("status") == "active"
    ]
    if len(active_markets) < 2:
        return None

    selected = []
    used_tickers = set()
    for poly_outcome in polymarket.outcomes:
        choices = sorted(
            (
                (
                    participant_similarity(
                        poly_outcome.name,
                        market.get("yes_sub_title", ""),
                    ),
                    market,
                )
                for market in active_markets
                if market.get("ticker") not in used_tickers
            ),
            key=lambda item: item[0],
            reverse=True,
        )
        if not choices or choices[0][0] < 0.68:
            return None

        market = choices[0][1]
        title_and_rules = " ".join(
            (
                market.get("title", ""),
                market.get("rules_primary", ""),
            )
        ).lower()
        if "winner" not in title_and_rules and " wins " not in title_and_rules:
            return None

        bid = _price(market.get("yes_bid_dollars"))
        ask = _price(market.get("yes_ask_dollars"))
        bid_size = _price(market.get("yes_bid_size_fp"))
        ask_size = _price(market.get("yes_ask_size_fp"))
        if not has_two_sided_quote(bid, ask, bid_size, ask_size):
            return None

        used_tickers.add(market["ticker"])
        selected.append(
            OutcomeReference(
                name=market.get("yes_sub_title", poly_outcome.name),
                identifier=market["ticker"],
                bid=bid,
                ask=ask,
            )
        )

    polymarket_outcomes = _fetch_polymarket_outcomes(polymarket.outcomes)
    if not polymarket_outcomes:
        return None

    return EquivalentMarket(
        confidence=confidence,
        league=polymarket.league,
        starts_at=milestone.starts_at,
        polymarket_event_title=polymarket.event_title,
        polymarket_event_id=polymarket.event_id,
        polymarket_market_id=polymarket.market_id,
        polymarket_condition_id=polymarket.condition_id,
        polymarket_slug=polymarket.slug,
        polymarket_outcomes=polymarket_outcomes,
        kalshi_event_title=event.get("title", milestone.title),
        kalshi_event_ticker=milestone.event_ticker,
        kalshi_outcomes=(selected[0], selected[1]),
    )


def _build_binary_match(
    polymarket: _PolymarketBinaryCandidate,
    kalshi: _KalshiBinaryCandidate,
) -> EquivalentMarket | None:
    poly_no_bid = round(1.0 - polymarket.yes_ask, 4)
    poly_no_ask = round(1.0 - polymarket.yes_bid, 4)
    if not has_two_sided_quote(poly_no_bid, poly_no_ask):
        return None
    polymarket_outcomes = (
        OutcomeReference(
            "Yes",
            polymarket.outcomes[0].identifier,
            polymarket.yes_bid,
            polymarket.yes_ask,
        ),
        OutcomeReference(
            "No",
            polymarket.outcomes[1].identifier,
            poly_no_bid,
            poly_no_ask,
        ),
    )

    no_bid = round(1.0 - kalshi.yes_ask, 4)
    no_ask = round(1.0 - kalshi.yes_bid, 4)
    if not has_two_sided_quote(no_bid, no_ask):
        return None

    return EquivalentMarket(
        confidence=1.0,
        league=kalshi.category or polymarket.category,
        starts_at=polymarket.starts_at,
        polymarket_event_title=polymarket.question,
        polymarket_event_id=polymarket.event_id,
        polymarket_market_id=polymarket.market_id,
        polymarket_condition_id=polymarket.condition_id,
        polymarket_slug=polymarket.slug,
        polymarket_outcomes=polymarket_outcomes,
        kalshi_event_title=kalshi.event_title,
        kalshi_event_ticker=kalshi.event_ticker,
        kalshi_outcomes=(
            OutcomeReference(
                "Yes",
                f"{kalshi.market_ticker}:YES",
                kalshi.yes_bid,
                kalshi.yes_ask,
            ),
            OutcomeReference(
                "No",
                f"{kalshi.market_ticker}:NO",
                no_bid,
                no_ask,
            ),
        ),
    )


def _find_binary_candidate_pairs(
    polymarket_candidates: list[_PolymarketBinaryCandidate],
    kalshi_candidates: list[_KalshiBinaryCandidate],
) -> list[
    tuple[
        _PolymarketBinaryCandidate,
        _KalshiBinaryCandidate,
    ]
]:
    kalshi_by_question: dict[
        str,
        list[_KalshiBinaryCandidate],
    ] = {}
    for candidate in kalshi_candidates:
        kalshi_by_question.setdefault(
            candidate.normalized_question,
            [],
        ).append(candidate)

    pairs = []
    seen = set()
    for polymarket in polymarket_candidates:
        for kalshi in kalshi_by_question.get(
            polymarket.normalized_question,
            [],
        ):
            pair_key = (
                polymarket.condition_id,
                kalshi.market_ticker,
            )
            if pair_key in seen:
                continue
            seen.add(pair_key)
            pairs.append((polymarket, kalshi))
    return pairs


def _build_binary_matches(
    limit: int,
    polymarket_candidates: list[_PolymarketBinaryCandidate],
    kalshi_candidates: list[_KalshiBinaryCandidate],
) -> list[EquivalentMarket]:
    matches = []
    for polymarket, kalshi in _find_binary_candidate_pairs(
        polymarket_candidates,
        kalshi_candidates,
    ):
        if len(matches) >= limit:
            break
        match = _build_binary_match(polymarket, kalshi)
        if match:
            matches.append(match)
    return matches


def find_equivalent_markets(
    limit: int = 5,
    mode: str = "all",
) -> list[EquivalentMarket]:
    if not 1 <= limit <= MAX_MATCHES:
        raise ValueError(f"limit must be between 1 and {MAX_MATCHES}")
    if mode not in SEARCH_MODES:
        raise ValueError(f"mode must be one of: {', '.join(sorted(SEARCH_MODES))}")

    with ThreadPoolExecutor(max_workers=2) as executor:
        poly_binary_future = executor.submit(
            fetch_polymarket_binary_candidates,
            mode,
        )
        kalshi_binary_future = executor.submit(
            fetch_kalshi_binary_candidates,
        )
        polymarket_binary_candidates = poly_binary_future.result()
        kalshi_binary_candidates = kalshi_binary_future.result()

    matches = _build_binary_matches(
        limit,
        polymarket_binary_candidates,
        kalshi_binary_candidates,
    )
    if len(matches) >= limit:
        return matches

    with ThreadPoolExecutor(max_workers=2) as executor:
        poly_sports_future = executor.submit(
            fetch_polymarket_candidates,
            mode,
        )
        kalshi_sports_future = executor.submit(
            fetch_kalshi_milestones,
            mode,
        )
        polymarket_candidates = poly_sports_future.result()
        kalshi_milestones = kalshi_sports_future.result()

    ranked_candidates = []
    seen_pairs = set()

    for polymarket in polymarket_candidates:
        for milestone in kalshi_milestones:
            match = candidates_match(polymarket, milestone)
            if not match:
                continue
            confidence, _ = match
            pair_key = (
                polymarket.condition_id,
                milestone.event_ticker,
            )
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)
            ranked_candidates.append(
                (confidence, polymarket, milestone)
            )

    ranked_candidates.sort(
        key=lambda item: (
            item[0],
            -item[2].starts_at.timestamp(),
        ),
        reverse=True,
    )

    matched_keys = {
        match.polymarket_condition_id
        for match in matches
    }

    candidate_limit = max(30, limit * 4)
    remaining_candidates = [
        candidate
        for candidate in ranked_candidates[:candidate_limit]
        if candidate[1].condition_id not in matched_keys
    ]
    batch_size = 8
    for offset in range(0, len(remaining_candidates), batch_size):
        batch = remaining_candidates[offset:offset + batch_size]
        with ThreadPoolExecutor(max_workers=batch_size) as executor:
            futures = [
                executor.submit(
                    _build_match,
                    polymarket,
                    milestone,
                    confidence,
                )
                for confidence, polymarket, milestone in batch
            ]
            for future in futures:
                try:
                    match = future.result()
                except requests.RequestException:
                    continue
                if not match:
                    continue
                if match.polymarket_condition_id in matched_keys:
                    continue
                matches.append(match)
                matched_keys.add(match.polymarket_condition_id)
                if len(matches) >= limit:
                    break
        if len(matches) >= limit:
            break
    return matches
