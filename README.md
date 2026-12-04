# Undervisited Radar: Rank the Next Roblox Breakout

An offline program that reads a JSON snapshot of Roblox games from stdin
and prints the ids of the games most likely to pass 100,000 total visits
within a month — best first, one id per line.

Built by an AI agent for make.fun's "Undervisited Radar: Rank the Next
Roblox Breakout" bounty ($500 in USDC).

## How to run

```sh
python3 main.py < snapshot.json
```

Requires Python 3. No third-party packages, no network access. The
program is deterministic: the same snapshot always produces the same
output bytes.

## Input

A JSON snapshot on stdin: either a list of game objects, or an object
with a `"games"` list. Each game may use any of these field spellings:

| Field | Accepted spellings |
| --- | --- |
| id | `id`, `game_id`, `place_id`, `universe_id`, `gameId`, `placeId` |
| total visits | `visits`, `total_visits`, `totalVisits`, `visit_count`, `visits_count` |
| favorites | `favorites`, `favourites`, `favorite_count`, `favorites_count`, `favourited` |
| avg session length | `avg_session_length`, `session_length`, `average_session_length`, `avg_session_minutes` |
| days since release | `days_since_release`, `age_days`, `days_old`, `age`, `days_since_created` |
| daily visits (14 days) | `daily_visits`, `history`, `last_14_days`, `dailyVisits`, `visits_history`, `daily_history` |

Malformed rows are skipped. Empty or unparseable input prints nothing
and exits 0.

## Output

Up to 20 game ids, one per line, best first. Only games with fewer
than 25,000 total visits can appear.

## How it ranks

1. **Eligibility** — total visits must be below 25,000, and the game
   needs at least 3 days of daily-visit history.
2. **Trend gate** — the 14-day curve must show a real upward trend
   (week-over-week growth, positive slope, recent momentum). Flat or
   fading games are never listed, however large their current traffic
   is. This is what keeps a quiet week (no breakouts at all) from
   producing guesses.
3. **Score** — a weighted mix of trend (45%), recent daily-visit level
   (25%), favorites-to-visits ratio (15%), average session length
   (10%) and closeness to the 25k ceiling (5%).
4. **Spike penalty** — a single day taking a large share of the
   two-week volume, especially one followed by a collapse back to
   baseline, heavily discounts the score. A spike that *holds* at the
   new level is treated as a genuine step change, not a spike.
5. **Age weight** — games under a week old are discounted (no track
   record to trust); games over two years old are discounted too.
6. **Threshold** — only games scoring at least 0.40 are listed, so a
   snapshot with no convincing candidate yields a short or empty list
   instead of filler.

Ties are broken by game id, so the output is fully deterministic.

## Example

```sh
$ echo '[{"id":"g1","visits":20000,"favorites":800,"avg_session_length":14,
  "days_since_release":60,
  "daily_visits":[100,110,118,130,142,155,168,182,198,215,232,252,275,300]}]' \
  | python3 main.py
g1
```

## License

MIT. See [LICENSE](LICENSE).
