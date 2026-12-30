"""Starter utilities for building a sports betting model on ParlayAPI.

This module leans on the devig math that ships inside the `parlay-api` SDK
(`ParlayAPI.devig`, `ParlayAPI.edge`, `ParlayAPI.american_to_implied`) and adds
the glue you need around it: sandbox fetchers that work with no API key,
edge scanning across books, Kelly staking, and closing line value (CLV)
helpers for backtesting.

Usage:

    python model.py            # runs a small demo against the free sandbox

    from model import prop_edges, kelly_fraction, clv
    edges = prop_edges(props_rows, baseline_book="your_reference_book")

Built by the ParlayAPI team. Docs: https://parlay-api.com/docs
"""

from __future__ import annotations

import argparse
import math
import os
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Iterable

import requests
from parlay_api import ParlayAPI

BASE_URL = "https://parlay-api.com"

# ---------------------------------------------------------------------------
# Fetchers
#
# The /v1/sandbox/* endpoints need NO API key and never touch your credits.
# They serve deterministic fake games with realistic shapes, which makes them
# ideal for wiring up and unit testing a pipeline. When you are ready for
# real odds, create a free key (1,000 credits/month, no card) at
# https://parlay-api.com and switch to the ParlayAPI client.
# ---------------------------------------------------------------------------


def fetch_sandbox_odds(sport_key: str = "basketball_nba",
                       timeout: float = 30.0) -> list[dict]:
    """Game-line odds from the keyless sandbox. TOA-shaped event list."""
    r = requests.get(
        f"{BASE_URL}/v1/sandbox/sports/{sport_key}/odds",
        params={"markets": "h2h", "oddsFormat": "american"},
        timeout=timeout,
    )
    r.raise_for_status()
    return r.json()


def fetch_sandbox_props(sport_key: str = "basketball_nba",
                        timeout: float = 30.0) -> list[dict]:
    """Player props from the keyless sandbox. Flat rows with paired prices."""
    r = requests.get(
        f"{BASE_URL}/v1/sandbox/sports/{sport_key}/props",
        timeout=timeout,
    )
    r.raise_for_status()
    payload = r.json()
    return payload.get("props", payload) if isinstance(payload, dict) else payload


def make_client(api_key: str | None = None) -> ParlayAPI:
    """Live client. Reads PARLAYAPI_KEY or PARLAY_API_KEY when no key is passed."""
    return ParlayAPI(api_key=api_key or os.environ.get("PARLAYAPI_KEY")
                     or os.environ.get("PARLAY_API_KEY"))


# ---------------------------------------------------------------------------
# Odds flattening and line shopping
# ---------------------------------------------------------------------------


def flatten_game_lines(events: list[dict]) -> list[dict]:
    """Flatten TOA-shaped events into one row per (event, book, outcome)."""
    rows: list[dict] = []
    for ev in events:
        for bk in ev.get("bookmakers", []):
            for mkt in bk.get("markets", []):
                for out in mkt.get("outcomes", []):
                    rows.append({
                        "event_id": ev.get("id"),
                        "commence_time": ev.get("commence_time"),
                        "home_team": ev.get("home_team"),
                        "away_team": ev.get("away_team"),
                        "bookmaker": bk.get("key"),
                        "market": mkt.get("key"),
                        "outcome": out.get("name"),
                        "price": out.get("price"),
                        "point": out.get("point"),
                    })
    return rows


def best_prices(rows: Iterable[dict]) -> dict[tuple, dict]:
    """Best available price per (event, market, outcome) across all books.

    American odds: a higher number always pays more, on both sides of zero,
    so plain max() is the right comparison.
    """
    best: dict[tuple, dict] = {}
    for row in rows:
        if row.get("price") is None:
            continue
        key = (row["event_id"], row["market"], row["outcome"], row.get("point"))
        if key not in best or row["price"] > best[key]["price"]:
            best[key] = row
    return best


# ---------------------------------------------------------------------------
# Fair probabilities and edges
# ---------------------------------------------------------------------------


@dataclass
class Edge:
    """A price comparison against a chosen reference in one snapshot."""

    player: str
    market: str
    line: float
    side: str            # "over" or "under"
    book: str
    price: int | float   # the price you would take, American
    fair_prob: float     # baseline no-vig probability of that side
    edge_pct: float      # fair_prob minus the implied prob of `price`

    canonical_event_id: str = ""
    period: str = ""
    sport_key: str = ""

    def __str__(self) -> str:
        scope = f"{self.canonical_event_id} {self.period} " if self.canonical_event_id else ""
        return (f"{scope}{self.player} {self.market} {self.side} {self.line} "
                f"@ {self.price:+} ({self.book}): fair {self.fair_prob:.1%}, "
                f"edge {self.edge_pct * 100:+.2f} pts")


@dataclass(frozen=True)
class _Prop:
    sport: str
    event: str
    period: str
    player: str
    market: str
    line: float


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _american(value):
    price = _number(value)
    if price is not None and price.is_integer() and abs(price) >= 100:
        return int(price)
    return None


def _prop_snapshot(rows):
    """One pair per sportsbook and selection. A repeated matchup needs its own ID."""
    groups = defaultdict(lambda: defaultdict(set))
    for row in rows:
        if not isinstance(row, dict) or row.get("is_dfs_flat_payout") or row.get("dfs_normalized"):
            continue
        book = _text(row.get("bookmaker"))
        sport = _text(row.get("sport_key"))
        event = _text(row.get("canonical_event_id"))
        period = _text(row.get("period"))
        player = _text(row.get("player") or row.get("player_name"))
        market = _text(row.get("market_key"))
        line = _number(row.get("line"))
        if not all((book, sport, event, period, player, market)) or line is None:
            continue
        if period.casefold() in {"unknown", "unspecified", "ambiguous"}:
            continue
        key = _Prop(sport, event, period, player, market, line)
        pair = (_american(row.get("over_price")), _american(row.get("under_price")))
        groups[key][book].add(pair)
    # Never pick a winner from conflicting repeats based on input order.
    for selection, books in groups.items():
        yield selection, {b: next(iter(pairs)) for b, pairs in books.items() if len(pairs) == 1}


def _reference(books, book, method):
    pair = books.get(book)
    if pair is None or None in pair:
        return None
    return ParlayAPI.devig(*pair, method=method)


def fair_probs_from_book(props_rows: list[dict], book: str = "draftkings",
                         method: str = "power") -> dict[tuple, tuple[float, float]]:
    """Return paired reference probabilities keyed by (player, market, line).

    The legacy three-part key cannot distinguish multiple games or periods.
    Omit collisions across the snapshot. Use prop_edges for scoped comparisons.
    """
    fair = {}
    seen = set()
    for selection, books in _prop_snapshot(props_rows):
        key = (selection.player, selection.market, selection.line)
        if key in seen:
            fair.pop(key, None)
            continue
        seen.add(key)
        pair = _reference(books, book, method)
        if pair is not None:
            fair[key] = pair
    return fair


def prop_edges(props_rows: list[dict], baseline_book: str = "draftkings",
               min_edge: float = 0.0, method: str = "power") -> list[Edge]:
    """Compare matching American prices within a single flat prop snapshot.

    Each eligible row needs a sport, canonical game ID, known period, player,
    market, line and book. A difference depends on the chosen reference.
    The threshold is a probability fraction (0.01 equals one percentage point).
    """
    edges: list[Edge] = []
    for key, books in _prop_snapshot(props_rows):
        fair = _reference(books, baseline_book, method)
        if fair is None:
            continue
        for book, prices in books.items():
            if book == baseline_book:
                continue
            for side, price, fair_p in zip(("over", "under"), prices, fair):
                if price is None:
                    continue
                difference = ParlayAPI.edge(price, fair_p)
                if difference >= min_edge:
                    edges.append(Edge(
                        player=key.player, market=key.market, line=key.line, side=side,
                        book=book, price=price, fair_prob=fair_p, edge_pct=difference,
                        canonical_event_id=key.event, period=key.period, sport_key=key.sport,
                    ))
    edges.sort(key=lambda e: e.edge_pct, reverse=True)
    return edges


def two_way_quotes(events):
    """Yield complete two-team markets from a single American-odds response."""
    def key(row, field):
        value = row.get(field) if isinstance(row, dict) else None
        return value.strip() if isinstance(value, str) else ""

    def items(row, field):
        value = row.get(field)
        return value if isinstance(value, list) else []

    def valid_price(value):
        return (isinstance(value, (float, int)) and abs(value) >= 100
                and (isinstance(value, int) or value.is_integer()))

    # Repeated event IDs can mean two responses were concatenated.
    ids = Counter(key(event, "id") for event in events)
    for event in events:
        event_id = key(event, "id")
        if not event_id or ids[event_id] != 1:
            continue
        teams = {key(event, "home_team"), key(event, "away_team")}
        if len(teams) != 2 or "" in teams:
            continue
        books = items(event, "bookmakers")
        counts = Counter(key(book, "key") for book in books)
        for book in books:
            name = key(book, "key")
            if not name or counts[name] != 1:
                continue
            markets = [m for m in items(book, "markets") if key(m, "key") == "h2h"]
            if len(markets) != 1:
                continue
            sides = items(markets[0], "outcomes")
            # Check the original market before dropping anything, including a null Draw.
            if len(sides) != 2 or {key(side, "name") for side in sides} != teams:
                continue
            if all(side.get("point") is None and valid_price(side.get("price")) for side in sides):
                yield event, event_id, name, {key(side, "name"): side["price"] for side in sides}


def h2h_edges(events: list[dict], baseline_book: str = "draftkings",
              min_edge: float = 0.0, method: str = "multiplicative") -> list[dict]:
    """Compare complete two-way American moneylines from one board at a time.

    Skip ambiguous IDs, duplicate books or markets, and partial or three-way
    prices. Feed each new response separately, even for the same game.
    """
    boards = defaultdict(dict)
    for event, event_id, name, prices in two_way_quotes(events):
        boards[event_id][name] = (event, prices)

    edges: list[dict] = []
    for event_id, books in boards.items():
        if baseline_book not in books:
            continue
        _, pair = books[baseline_book]
        fair = dict(zip(pair, ParlayAPI.devig(*pair.values(), method=method)))
        for name, (event, prices) in books.items():
            if name == baseline_book:
                continue
            for outcome, price in prices.items():
                difference = ParlayAPI.edge(price, fair[outcome])
                if difference >= min_edge:
                    edges.append(dict(
                        event_id=event_id, commence_time=event.get("commence_time"),
                        home_team=event["home_team"], away_team=event["away_team"],
                        bookmaker=name, market="h2h", outcome=outcome, price=price,
                        point=None, fair_prob=fair[outcome], edge_pct=difference,
                    ))
    edges.sort(key=lambda e: e["edge_pct"], reverse=True)
    return edges


# ---------------------------------------------------------------------------
# Staking
# ---------------------------------------------------------------------------


def kelly_fraction(fair_prob: float, american_price: int | float,
                   multiplier: float = 0.25) -> float:
    """Fractional Kelly stake as a share of bankroll. 0.0 when there is no edge.

    Full Kelly assumes your probabilities are exactly right. They are not,
    so practitioners scale it down; 0.25 (quarter Kelly) is a common choice.
    """
    b = ParlayAPI.american_to_decimal(american_price) - 1.0  # net win per unit
    q = 1.0 - fair_prob
    if b <= 0:
        return 0.0
    f = (b * fair_prob - q) / b
    return max(0.0, f * multiplier)


def expected_roi(fair_prob: float, american_price: int | float) -> float:
    """Expected return per unit staked, given a fair win probability."""
    dec = ParlayAPI.american_to_decimal(american_price)
    return fair_prob * (dec - 1.0) - (1.0 - fair_prob)


# ---------------------------------------------------------------------------
# Closing line value
# ---------------------------------------------------------------------------


def clv(taken_price: int | float, closing_price: int | float,
        closing_fair_prob: float | None = None) -> dict[str, float]:
    """Compare a recorded price with the posted or no-vig closing benchmark.

    Pass the closing fair probability of the same selection as a fraction
    strictly between zero and one to use it for both measures. Omit it to
    compare with the posted closing quote, including the book's margin.

    prob_clv is a probability difference (0.01 means one percentage point).
    decimal_clv_pct is a percentage relative to the benchmark decimal price.
    """
    taken_p = ParlayAPI.american_to_implied(taken_price)
    taken_dec = ParlayAPI.american_to_decimal(taken_price)
    if closing_fair_prob is None:
        close_p = ParlayAPI.american_to_implied(closing_price)
        relative_price = taken_dec / ParlayAPI.american_to_decimal(closing_price)
    else:
        if (not isinstance(closing_fair_prob, (int, float))
                or not 0 < closing_fair_prob < 1):
            raise ValueError("Use a closing probability strictly between 0 and 1.")
        close_p = closing_fair_prob
        # The fair decimal price is 1 / close_p.
        relative_price = taken_dec * close_p
    return {
        "prob_clv": close_p - taken_p,
        "decimal_clv_pct": (relative_price - 1.0) * 100.0,
    }


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------


PREVIEWS = {"nba": "basketball_nba", "nhl": "icehockey_nhl"}
PAIR = ("fanduel", "betrivers")


def _paired_games(events):
    """Keep the existing two-way validation and read only market-level clocks."""
    games = defaultdict(dict)
    for event, event_id, book, prices in two_way_quotes(events):
        if book not in PAIR:
            continue
        row = next(b for b in event["bookmakers"]
                   if isinstance(b, dict) and _text(b.get("key")) == book)
        if row.get("topped_up"):
            continue
        market = next(m for m in row["markets"]
                      if isinstance(m, dict) and _text(m.get("key")) == "h2h")
        clock = _text(market.get("last_update")) or "unknown"
        if all(s.isprintable() for s in (event_id, *prices, clock)):
            games[event_id][book] = (prices, clock)
    return {eid: quotes for eid, quotes in games.items() if len(quotes) == len(PAIR)}


def preview(league: str) -> int:
    """One opt-in public request. Never use the account client or retry."""
    sport = PREVIEWS[league]
    try:
        with requests.Session() as session:
            session.trust_env = False  # Skip local netrc credentials.
            response = session.get(f"{BASE_URL}/v1/try/{sport}/odds",
                                   timeout=10, allow_redirects=False)
            if response.status_code != 200:
                print(f"Preview unavailable (HTTP {response.status_code}). No retries.")
                return 1
            data = response.json()
    except (requests.RequestException, ValueError):
        print("Could not read the public preview. No retries.")
        return 1

    events = data.get("events") if isinstance(data, dict) else None
    if (not isinstance(events, list) or len(events) > 5 or data.get("sport_key") != sport
            or type(data.get("events_returned")) is not int or data["events_returned"] != len(events)
            or any(not isinstance(e, dict) or e.get("sport_key") != sport
                   or not isinstance(e.get("bookmakers"), list) for e in events)):
        print("Unexpected preview format. Coverage unknown.")
        return 1
    if not events:
        print(f"The {league.upper()} preview returned zero games.")
        return 0

    games = _paired_games(events)
    print(f"{league.upper()} sample: {len(games)} of {len(events)} games have complete "
          "FanDuel and BetRivers money lines after excluding supplemental rows.")
    if not games:
        print("No matching pair in this sample. Check your market before budgeting.")
        return 0
    eid, books = next(iter(games.items()))
    print(f"First match {eid} | American odds | market timestamps can differ")
    for book in PAIR:
        prices, clock = books[book]
        sides = " / ".join(f"{team} {int(prices[team]):+d}" for team in sorted(prices))
        print(f"  {book}: {sides} | market update {clock}")

    print("\nThis public check used no credits. A separate standard odds request "
          "for one sport, one US region and money lines costs one credit.")
    print("20 nights x 4 hours, one request per interval, no extras or retries:")
    campaign = f"utm_source=github&utm_medium=model_cli&utm_campaign=cli_{league}_board"
    print(f"  Every 5 minutes: 960 credits. Free (1,000/month)\n"
          f"  {BASE_URL}/signup?{campaign}&utm_content=five_min")
    print(f"  Every minute: 4,800 credits. Starter (20,000/month)\n"
          f"  {BASE_URL}/signup?tier=starter&billing_interval=month&{campaign}&utm_content=one_min")
    print(f"Check current prices and limits: {BASE_URL}/pricing")
    return 0


def main() -> None:
    print("Fetching keyless sandbox odds from", BASE_URL)
    events = fetch_sandbox_odds("basketball_nba")
    print(f"{len(events)} fictional NBA events")
    if events:
        first = events[0]
        print(f"First matchup: {first['away_team']} @ {first['home_team']}")
    edges = h2h_edges(events, baseline_book="draftkings", min_edge=0.01)
    print("\nPrice differences against the DraftKings two-way reference "
          "(fictional quotes, at least one probability point):")
    for e in edges[:5]:
        stake = kelly_fraction(e["fair_prob"], e["price"])
        print(f"  {e['away_team']} @ {e['home_team']}: {e['outcome']} "
              f"{e['price']:+} ({e['bookmaker']}), fair {e['fair_prob']:.1%}, "
              f"edge {e['edge_pct'] * 100:+.2f} pts, "
              f"quarter-Kelly {stake:.2%} of bankroll")
    if not edges:
        print("  (no comparisons met the threshold in this response)")

    print("\nNext: open 02-backtest-clv.ipynb to compare closing prices "
          "on a seeded synthetic dataset.")


    print("Or check a public sample without a key: python model.py --preview nba "
          "or python model.py --preview nhl")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the fictional NBA demo or check two books.")
    parser.add_argument("--preview", choices=PREVIEWS, help="request one public sample")
    args = parser.parse_args()
    if args.preview:
        raise SystemExit(preview(args.preview))
    main()
