# NBA prices in Python

**ParlayAPI account:** Free 1,000 credits a month, no card. Starter is $5 a month for 20,000 credits ([all plans](https://parlay-api.com/pricing)).

**First command** (Python 3.10 or later, no key needed, fictional sandbox games):

```sh
git clone https://github.com/JacobiusMakes/betting-model-starter && cd betting-model-starter
python3 -m venv .venv && . .venv/bin/activate && python -m pip install requests "parlay-api>=0.3.2" && python model.py
```

**How often do both books have a price?** After setup, pick a league and run one command.

```sh
python model.py --preview nba
python model.py --preview nhl
```

Each command makes one public request with no key or credit charge. In up to five games, count how many have a complete two-team money line from both FanDuel and BetRivers. The first match includes both prices at each book and the available market timestamps. Check those times before interpreting a difference. Supplemental rows marked `topped_up` are excluded. This sample can miss games or books.

For a monthly tracker, 20 four-hour nights at five-minute intervals use 960 credits on the standard odds route. At one minute, that becomes 4,800. The example prints the matching Free and Starter options after a successful comparison. Both estimates assume one league, one US region, one market and no extra calls. Running these commands starts no tracker.

**Hockey in Canada** · [Check an NHL sample](https://parlay-api.com/tools/nhl-odds-canada?utm_source=github&utm_medium=model_readme&utm_campaign=starter_nhl_en) · [Vérifier les cotes de la LNH en français](https://parlay-api.com/tools/cotes-lnh?utm_source=github&utm_medium=model_readme&utm_campaign=starter_lnh_fr)

**You took +100 and the team closed at −105.** [Did you beat the close?](#did-you-beat-the-close-after-removing-the-margin) Run the example offline, then price a 20-night NBA tracker.

**What did a 54–46 record earn?** [Run the NBA spread model in Colab](https://colab.research.google.com/github/JacobiusMakes/betting-model-starter/blob/main/04-nba-spread-model.ipynb). Price the same record four ways, then train a separate model on two fictional seasons and test it on a third. [Download the fictional nba_games.csv](https://raw.githubusercontent.com/JacobiusMakes/betting-model-starter/main/examples/fictional/nba_games.csv) if you already have the Python snippet. No API key required.

Which book shows the best price for the same team? Open the first notebook to compare a fictional NBA money line across bookmakers. [Can two pulls create a false price gap?](#can-two-pulls-create-a-false-price-gap) See what happens when one book goes missing. In the second, compare an earlier +120 quote with a +105 close, then see what you can learn from a table that contains *only* closing prices.

| Exercise | What you can run |
| --- | --- |
| [1. Compare NBA prices in Colab](https://colab.research.google.com/github/JacobiusMakes/betting-model-starter/blob/main/01-fetch-odds.ipynb) | Read a public sandbox board. Match quotes by event ID and team, keep ties for the best price, remove the two-way margin and inspect paired player props. |
| [2. Compare closing prices in Colab](https://colab.research.google.com/github/JacobiusMakes/betting-model-starter/blob/main/02-backtest-clv.ipynb) | Reproduce the +120 example. Compare 240 seeded fictional games across four simulated bookmakers, then plot the differences and hypothetical results. The default run makes zero odds requests. |
| [3. Remove the margin in Colab](https://colab.research.google.com/github/JacobiusMakes/betting-model-starter/blob/main/03-nba-odds-margin.ipynb) | Why can −120 and −105 both give a team 50%? Run the worked example, then compare DraftKings and FanDuel in a saved NBA sample. No key or installation required in Colab. |
| [Run the Python module](model.py) | Print a summary of a fictional NBA board from your terminal. [Check two player props for a game mismatch](#are-you-comparing-the-same-game) before estimating a price difference. |

**Try a real game.** [Open the public NBA preview](https://parlay-api.com/try?utm_source=github&utm_medium=model_notebook&utm_campaign=model_price_lab). Pick one team and record the event ID, bookmaker, money line and any supplied market update time. Keep those details together when you compare a later observation.

[Read the filled-in example](03-nba-odds-margin.ipynb) or [save a public NBA response](https://jacobiusmakes.github.io/parlayapi-collections/two-books/) as `board.json` for the last cell. The comparison flags games missing one of the two books and shows how far apart the market timestamps are.

## Read the worked results

[View the executed notebook in Jupyter’s browser reader](https://nbviewer.org/github/JacobiusMakes/betting-model-starter/blob/main/worked/closing-prices-worked.ipynb). The first calculation shows the +120 and +105 comparison. Farther down, 41 simulated book-and-side observations clear the exercise’s threshold. The tables and chart are already filled in. You can also [read it on GitHub](worked/closing-prices-worked.ipynb).

[Download the same notebook, chart and labelled CSV](https://github.com/JacobiusMakes/betting-model-starter/releases/tag/nba-price-lab-v1) to teach or inspect the example offline.

## Run locally

The first command above installs only the two libraries `model.py` needs. The notebooks and tests use more: `python -m pip install -r requirements.txt`. To keep your own copy, [create one from this template](https://github.com/JacobiusMakes/betting-model-starter/generate). On Windows, activate the environment with `.venv\Scripts\activate`.

For a local notebook session, install JupyterLab in the same environment and open a notebook.

```sh
python -m pip install -r requirements.txt jupyterlab
jupyter lab
```

## Work with your own data

### Can two pulls create a false price gap?

At 6:00 you saved a two-sided DraftKings moneyline. At 6:10 you saw +120 at
FanDuel for the home team. The game ID matches. Did either response actually
show both books?

Run this fictional example after the local install. It uses no API key or credits.

```python
from model import h2h_edges

def quote(book, home, away):
    return {"key": book, "markets": [{"key": "h2h", "outcomes": [
        {"name": "Home", "price": home}, {"name": "Away", "price": away}
    ]}]}

def game(*books):
    return {"id": "nba-example", "home_team": "Home", "away_team": "Away",
            "bookmakers": list(books)}

dk = quote("draftkings", -110, -110)
fd = quote("fanduel", +120, -135)
early, late = [game(dk)], [game(fd)]
assert h2h_edges(early) == h2h_edges(late) == []
assert h2h_edges(early + late) == []  # repeated game ID

together = h2h_edges([game(dk, fd)])
print(f"{together[0]['outcome']}: {100 * together[0]['edge_pct']:+.2f} points")
```

Only the last example prints **Home: +4.55 points**. Removing the margin from
−110 on both sides gives 50%. At +120 the break-even rate is 45.45%. Subtract
the two and you have a difference against one book’s estimate. Neither price
tells you the team's true chance of winning.

Keep the response time with each board and run the comparison separately on
each pull. Check the market timestamps and settlement rules too. Even two
quotes in one response can have different ages.

**How many second looks fit?** Say you check the NBA board 20 times a night
for 30 nights in a billing month. One standard US moneyline request covers
the available games and books for that sport at one credit per request.
Count each additional billable pull, even if it still lacks a usable pair.

- 600 scheduled checks leave room for 400 extra checks on [Free with 1,000 credits](https://parlay-api.com/signup?utm_source=github&utm_medium=model_example&utm_campaign=nba_snapshot_pair&utm_content=scheduled).
- A second look after every check brings the total to 1,200 credits. [Starter at $5 a month](https://parlay-api.com/signup?tier=starter&billing_interval=month&utm_source=github&utm_medium=model_example&utm_campaign=nba_snapshot_pair&utm_content=second_look) includes 20,000.

This assumes no other usage. The example never retries automatically.
[Compare plans](https://parlay-api.com/pricing) or [check your current subscription](https://parlay-api.com/dashboard/billing).


### Are you comparing the same game?

A player shows up at 15.5 points on both Monday and Wednesday. The price at the second book looks better. Would your model notice the two books were quoting different games?

After the local install above, run this fictional example from the repository directory. It makes no requests.

```python
from model import prop_edges

monday = dict(
    sport_key="basketball_nba", canonical_event_id="game-a", period="FULL",
    player="Alex Example", market_key="player_points", line=15.5,
    bookmaker="reference", over_price=-110, under_price=-110,
)
offer = dict(monday, bookmaker="other", over_price=120, under_price=-140)
wednesday = dict(offer, canonical_event_id="game-b")
print(prop_edges([monday, wednesday], baseline_book="reference"))
for comparison in prop_edges([monday, offer], baseline_book="reference"):
    print(comparison)
```

The first comparison returns `[]`. On Monday the reference prices split evenly after removing the margin. The other book’s +120 needs a 45.45% win rate to break even. The difference is **4.55 percentage points** against that reference. Neither price tells you the true probability.

Use one snapshot of flat American odds rows. Match the sport, canonical game ID, period, player, market, line and side. Check player identity, quote times and settlement rules separately. The helper skips missing game IDs, unknown periods, flat-payout fantasy entries and conflicting repeats from one book. The reference needs both prices. The older `fair_probs_from_book` dictionary omits a player, market and line combination if it spans multiple games or periods.

[Check NBA player points coverage](https://github.com/JacobiusMakes/parlay-api-python/tree/main/examples/nba-player-points#2-check-the-market-once) with a private key for zero credits. Confirm an actual matching pair before scaling up. One NBA props page per check over three hours on 15 nights, stopping before tipoff, costs:

| Check every | Pages per month | At 3 credits per page | Monthly allowance |
| --- | ---: | ---: | --- |
| 10 minutes | 270 | 810 | [Free · 1,000 credits](https://parlay-api.com/signup?utm_source=github&utm_medium=model_example&utm_campaign=prop_game_match&utm_content=ten_minute) |
| 5 minutes | 540 | 1,620 | [Starter · 20,000 credits](https://parlay-api.com/signup?tier=starter&billing_interval=month&utm_source=github&utm_medium=model_example&utm_campaign=prop_game_match&utm_content=five_minute) |

Two pages per check double the estimate. Count retries and other calls separately. See [current plans](https://parlay-api.com/pricing) or [manage your subscription](https://parlay-api.com/dashboard/billing).

### How much does it cost to track NBA player props?

[Run the player prop check in Colab](https://colab.research.google.com/github/JacobiusMakes/betting-model-starter/blob/main/01-fetch-odds.ipynb#scrollTo=cost-intro). Try five-minute checks for four hours on ten nights. One page per check uses 1,440 credits. Two pages use 2,880. Change the schedule locally, then check a real player's coverage before you collect prices.

**Working on spreads?** [Run the fourth notebook](04-nba-spread-model.ipynb) to see why a four-point home win pays at −3.5, pushes at −4 and loses at −4.5. The final cell reads a single NBA spread CSV from the linked Python starter. Run the fictional example first, then use a private local copy for your own snapshot.

### Did you beat the close after removing the margin?

You took +100 before tipoff. Your team closed at −105 and the opponent at −115.
The posted price says you beat the close. Take the sportsbook’s margin out of
that two-way market and the answer flips.

Run this fictional example in the cloned project after the first install.
It makes no requests.

```python
from model import clv
from parlay_api import ParlayAPI

fair, _ = ParlayAPI.devig(-105, -115, method="multiplicative")
for label, probability in [("Posted", None), ("No vig", fair)]:
    result = clv(100, -105, closing_fair_prob=probability)
    points = 100 * result["prob_clv"]
    print(f"{label}: {points:+.2f} points, {result['decimal_clv_pct']:+.2f}% price gap")
```

The +100 entry needs 50% to break even. The posted −105 implies 51.22%.
Dividing that probability by the sum of both sides’ implied probabilities
gives 48.92%. The **+2.44%** gap against the posted payout becomes **−2.17%**
against the adjusted payout. Both percentages compare decimal prices including
stake. Neither tells you who won or whether the estimate was accurate.

**Updating an older copy?** With a fair probability, earlier versions of
`clv` still used the posted close for the decimal gap. Both fields now use
the selected benchmark. Omit the probability to reproduce the posted comparison.

**Budget an NBA tracker.** Save one US moneyline board every five minutes for
three hours on 20 nights. That’s 720 requests at one credit each. Budget one
closing-odds page with results per game date at ten credits each. The same
**920 credits** can require different plans depending on when you retrieve each close.

- The next day fits the 48-hour window. [Free with 1,000 credits](https://parlay-api.com/signup?utm_source=github&utm_medium=model_example&utm_campaign=nba_clv_basis&utm_content=next_day).
- Four days later fits seven days. [Starter at $5 a month](https://parlay-api.com/signup?tier=starter&billing_interval=month&utm_source=github&utm_medium=model_example&utm_campaign=nba_clv_basis&utm_content=four_days).
- Fourteen days later fits 30 days. [Pro at $20 a month](https://parlay-api.com/signup?tier=pro&billing_interval=month&utm_source=github&utm_medium=model_example&utm_campaign=nba_clv_basis&utm_content=two_weeks).

Assumes 20 distinct UTC game dates and all calls in one billing period.
Allow for retries, extra pages and other usage. [Check archive coverage](https://parlay-api.com/historical-coverage)
and verify your exact game, book, side and settlement rules. Keep a timestamped
record of the earlier price. A closing row alone can’t recreate it.
[Check an existing subscription](https://parlay-api.com/dashboard/billing).


### How do I get the closing line for an NBA game?

[Open the closing-price notebook](https://colab.research.google.com/github/JacobiusMakes/betting-model-starter/blob/main/02-backtest-clv.ipynb) and set `ARCHIVE_DATE` to your past UTC game date. Leave `USE_ARCHIVE = False` to check the published history window without a key. One page for yesterday and one for 14 days ago each cost 10 credits. Yesterday fits Free. For the older date, Pro is the first listed window that reaches back far enough.

The comparison recognizes `draftkings_an` as DraftKings and keeps the original source names for inspection. If two rows describe the same book and game, both sit out. That keeps a book from competing against itself.

The optional `USE_ARCHIVE` switch makes one authenticated closing-odds request for the selected game date, defaulting to yesterday in UTC. A page with rows costs 10 credits, even if no two books can be compared. An empty answer, such as a day without NBA games, costs none. Put your key in `PARLAYAPI_KEY` (`PARLAY_API_KEY` works too). Check the [free archive coverage lookup](https://parlay-api.com/historical-coverage) and [current plan terms](https://parlay-api.com/pricing) before enabling it. A saved key alone leaves the notebook on the synthetic example.

A close-to-close comparison tells you how far apart two books finished. Measuring a choice you could have made earlier requires a timestamped quote for the same event, market and side. Results from the seeded exercise are simulated.

Built by the ParlayAPI team. [MIT license](LICENSE) · [API documentation](https://parlay-api.com/docs) · [Python SDK](https://pypi.org/project/parlay-api/)
