"""Starter utilities for building a sports betting model on ParlayAPI.

This module leans on the devig math that ships inside the `parlay-api` SDK
(`ParlayAPI.devig`, `ParlayAPI.edge`, `ParlayAPI.american_to_implied`) and adds
the glue you need around it: sandbox fetchers that work with no API key,
edge scanning across books, Kelly staking, and closing line value (CLV)
helpers for backtesting.

Usage:

    python model.py            # runs a small demo against the free sandbox

    from model import prop_edges, kelly_fraction, clv
    edges = prop_edges(props_rows, baseline_book="pinnacle")

Built by the ParlayAPI team. Docs: https://parlay-api.com/docs
"""

from __future__ import annotations

import os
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
    """Live client. Reads PARLAYAPI_KEY from the environment when not passed."""
    return ParlayAPI(api_key=api_key or os.environ.get("PARLAYAPI_KEY"))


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
    """One positive-EV candidate found by scanning a props snapshot."""

    player: str
    market: str
    line: float
    side: str            # "over" or "under"
    book: str
    price: int | float   # the price you would take, American
    fair_prob: float     # baseline no-vig probability of that side
    edge_pct: float      # fair_prob minus the implied prob of `price`

    def __str__(self) -> str:
        return (f"{self.player} {self.market} {self.side} {self.line} "
                f"@ {self.price:+} ({self.book}): fair {self.fair_prob:.1%}, "
                f"edge {self.edge_pct * 100:+.2f} pts")


def fair_probs_from_book(props_rows: list[dict], book: str = "pinnacle",
                         method: str = "power") -> dict[tuple, tuple[float, float]]:
    """Devig one book's paired props into no-vig probabilities.

    Returns {(player, market_key, line): (fair_over, fair_under)}.
    The devig itself is `ParlayAPI.devig` from the SDK; `method="power"`
    handles skewed pairs better than the multiplicative default.
    """
    fair: dict[tuple, tuple[float, float]] = {}
    for row in props_rows:
        if row.get("bookmaker") != book:
            continue
        over, under = row.get("over_price"), row.get("under_price")
        if over is None or under is None:
            continue
        key = (row["player"], row["market_key"], row["line"])
        fair[key] = ParlayAPI.devig(over, under, method=method)
    return fair


def prop_edges(props_rows: list[dict], baseline_book: str = "pinnacle",
               min_edge: float = 0.0, method: str = "power") -> list[Edge]:
    """Scan every book's props against a sharp baseline book's no-vig line.

    A positive edge means the book is offering a better price than the
    baseline thinks the outcome is worth. This is the core loop of most
    top-down betting models: trust a sharp book's devigged probability,
    then shop everyone else for prices that beat it.
    """
    fair = fair_probs_from_book(props_rows, book=baseline_book, method=method)
    edges: list[Edge] = []
    for row in props_rows:
        book = row.get("bookmaker")
        if book == baseline_book:
            continue
        key = (row.get("player"), row.get("market_key"), row.get("line"))
        if key not in fair:
            continue  # only compare identical lines; off-line comparison needs a distribution model
        fair_over, fair_under = fair[key]
        for side, fair_p in (("over", fair_over), ("under", fair_under)):
            price = row.get(f"{side}_price")
            if price is None:
                continue
            edge_pct = ParlayAPI.edge(price, fair_p)
            if edge_pct >= min_edge:
                edges.append(Edge(
                    player=key[0], market=key[1], line=key[2], side=side,
                    book=book, price=price, fair_prob=fair_p, edge_pct=edge_pct,
                ))
    edges.sort(key=lambda e: e.edge_pct, reverse=True)
    return edges


def h2h_edges(events: list[dict], baseline_book: str = "pinnacle",
              min_edge: float = 0.0, method: str = "multiplicative") -> list[dict]:
    """Scan h2h moneylines across books against a sharp baseline book.

    Devigs the baseline book's two-way moneyline on each event, then checks
    every other book's price on the same outcome for positive edge.
    Works on any TOA-shaped event list, including the keyless sandbox.
    """
    rows = flatten_game_lines(events)
    h2h = [r for r in rows if r["market"] == "h2h" and r["price"] is not None]

    # Baseline fair probabilities per (event, outcome)
    fair: dict[tuple, float] = {}
    by_event: dict[str, list[dict]] = {}
    for r in h2h:
        if r["bookmaker"] == baseline_book:
            by_event.setdefault(r["event_id"], []).append(r)
    for event_id, pair in by_event.items():
        if len(pair) != 2:
            continue  # need a two-way market to devig; skip three-way here
        p_a, p_b = ParlayAPI.devig(pair[0]["price"], pair[1]["price"], method=method)
        fair[(event_id, pair[0]["outcome"])] = p_a
        fair[(event_id, pair[1]["outcome"])] = p_b

    edges: list[dict] = []
    for r in h2h:
        if r["bookmaker"] == baseline_book:
            continue
        fair_p = fair.get((r["event_id"], r["outcome"]))
        if fair_p is None:
            continue
        edge_pct = ParlayAPI.edge(r["price"], fair_p)
        if edge_pct >= min_edge:
            edges.append({**r, "fair_prob": fair_p, "edge_pct": edge_pct})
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
    """Closing line value of one bet.

    Compares the implied probability of the price you took against the
    implied probability of the closing price (devigged when you pass
    `closing_fair_prob`). Positive values mean you beat the close.

    Returns:
        prob_clv: probability points gained (closing implied minus taken implied)
        decimal_clv_pct: percent improvement in decimal-odds terms
    """
    taken_p = ParlayAPI.american_to_implied(taken_price)
    close_p = (closing_fair_prob if closing_fair_prob is not None
               else ParlayAPI.american_to_implied(closing_price))
    taken_dec = ParlayAPI.american_to_decimal(taken_price)
    close_dec = ParlayAPI.american_to_decimal(closing_price)
    return {
        "prob_clv": close_p - taken_p,
        "decimal_clv_pct": (taken_dec / close_dec - 1.0) * 100.0,
    }


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------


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


if __name__ == "__main__":
    main()
