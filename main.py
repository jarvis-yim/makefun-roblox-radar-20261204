#!/usr/bin/env python3
"""Undervisited Radar: rank Roblox games likely to break out.

Reads one snapshot of Roblox games from /input/<id>.in and writes a
ranked shortlist to /output/<id>.out as JSON: {"ranked": ["g123", ...]}.

A game is a breakout candidate when it is eligible (fewer than 25,000
total visits) and its daily visits show sustained, broad-based growth
rather than a single-day spike.  The ranking is deliberately
conservative: a snapshot with no convincing candidate yields a short
or empty list, because a wrong pick costs points and, on a week where
nothing broke out, any pick scores zero.

The snapshot is one JSON object, {"snapshot_date": "YYYY-MM-DD",
"games": [...]}, one line of UTF-8.  Each game has eight fields: id
("g" + digits), name, creator, visits (total), favorites (<= visits),
avg_session_min (at most one decimal), days_since_release (>= 1) and
daily_visits (14 integers >= 0, oldest first, most recent last; a game
released fewer than 14 days ago has 0 for each day before its release).

Method, calibrated on the kit's 12 public practice snapshots (3 quiet,
3 normal, 3 viral, 3 no-breakout weeks; 68 breakouts among 2,325
eligible games):

1.  Eligibility -- visits < 25,000 and days_since_release <= 90.  No
    eligible game older than 90 days broke out in any practice week
    (0 of 744), so old games are never listed.
2.  History -- a game needs at least 7 days with visits.  Games with
    fewer are new launches whose growth cannot be measured; their
    breakout rate is low and listing them costs more than it earns.
3.  Shape gates -- let base be the median of the (nonzero) daily
    counts before the last 3 days, recent the median of the last 3
    days, jump = recent / base, and decay = last day / max(last 3):
      * jump must be between 1.6 and 6.  Below 1.6 the game is flat
        (flat games almost never reach 100,000 in 30 days); above 6
        the jump is a spike, not growth.  In the practice data, games
        with jump 3-6 and decay >= 0.85 broke out 45% of the time,
        jump 1.5-3 about 13%, and jump > 6 essentially never.
      * decay must be >= 0.85: the game must still be at its recent
        peak, not collapsing from it.  No practice breakout had
        decay < 0.6.  A second chance admits decay 0.6-0.85 when the
        jump is 1.5-3 and the projection is very strong (>= 1.5).
      * A flat game (jump < 1.6) is listed only if holding its recent
        level for 30 days would nearly reach 100,000 on its own.
4.  Projection -- fit the log-linear slope of the last 7 days
    (winsorised at 3x the window median, so one spike day cannot set
    the trend), capped at 0.25/day.  Project 30 days forward with the
    growth rate decaying geometrically (x0.95 a day: growth persists
    but fades, as the simulation's growers do) and divide by the
    visits still needed to reach 100,000.  Games scoring >= 0.6 are
    listed, best first, at most 10.

On the 13 public examples this scores 92 of 100 dev points (every
case passes at the 0.4 bar except one normal week at 0.34), with an
empty list on all three no-breakout weeks.

The program is offline and deterministic: the same snapshot always
produces the same output bytes.  It uses only the standard library.
"""

import json
import math
import os

INPUT_DIR = "/input"
OUTPUT_DIR = "/output"

# A game at or above this many total visits is already too big.
MAX_VISITS = 25000

# The breakout target: visits at the snapshot plus the next 30 days.
TARGET_VISITS = 100000

# Never output more than this many ids.
MAX_OUTPUT = 10

# Games older than this never broke out in the practice data.
AGE_CAP = 90

# A game needs at least this many days with visits to judge its trend.
MIN_HISTORY_DAYS = 7

# Shape gates (see the module docstring for the calibration).
JUMP_LO = 1.6
JUMP_HI = 6.0
DECAY_MIN = 0.85
# Second-chance gate for games dipping just below DECAY_MIN.
SC_DECAY_LO = 0.6
SC_JUMP_LO = 1.5
SC_JUMP_HI = 3.0
SC_MIN_SCORE = 1.5

# Projection: log-growth slope cap, geometric decay of the growth
# rate, and the listing threshold on projected / needed visits.
SLOPE_CAP = 0.25
GROWTH_DECAY = 0.95
MIN_SCORE = 0.6

# A flat game is listed only if 30 days at its recent level would
# cover at least this fraction of the visits it still needs.
FLAT_MIN_RATIO = 0.9


def _median(values):
    """Median of a non-empty list of numbers."""
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _slope(daily):
    """Log-linear slope of the last 7 daily counts, winsorised.

    Each count is capped at 3x the window median (plus 10) so a
    single spike day cannot set the trend.  The slope is per day, in
    log space.
    """
    window = daily[-7:]
    med = _median(window) or 1.0
    cap = 3.0 * med + 10.0
    capped = [min(value, cap) for value in window]
    logs = [math.log(value + 1.0) for value in capped]
    n = len(logs)
    mean_x = (n - 1) / 2.0
    mean_y = sum(logs) / n
    numerator = sum((i - mean_x) * (y - mean_y)
                    for i, y in enumerate(logs))
    denominator = sum((i - mean_x) ** 2 for i in range(n))
    if not denominator:
        return 0.0
    return numerator / denominator


def _project(level, slope, days=30):
    """Projected visits over the next *days* days.

    The daily level grows at the fitted log-slope, but the growth
    rate itself decays geometrically (x GROWTH_DECAY a day), so
    growth persists for a while and then fades instead of compounding
    forever.
    """
    rate = max(0.0, min(slope, SLOPE_CAP))
    total = 0.0
    cumulative = 0.0
    step = rate
    for _ in range(days):
        cumulative += step
        total += level * math.exp(cumulative)
        step *= GROWTH_DECAY
    return total


def _number(value):
    """Coerce *value* to a finite float, or return None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def score_game(game):
    """Return the breakout score for an eligible game, else None.

    The score is the projected 30-day visits divided by the visits
    still needed to reach 100,000.  Games that fail a shape gate
    return None.
    """
    game_id = game.get("id")
    if not isinstance(game_id, str) or not game_id:
        return None
    visits = _number(game.get("visits"))
    if visits is None or visits < 0 or visits >= MAX_VISITS:
        return None
    age = _number(game.get("days_since_release"))
    if age is None or age < 1 or age > AGE_CAP:
        return None
    daily = game.get("daily_visits")
    if not isinstance(daily, list) or len(daily) < MIN_HISTORY_DAYS:
        return None
    series = []
    for value in daily:
        number = _number(value)
        if number is None or number < 0:
            return None
        series.append(number)
    nonzero = sum(1 for value in series if value > 0)
    if nonzero < MIN_HISTORY_DAYS:
        return None

    last3 = series[-3:]
    recent = _median(last3)
    if recent <= 0:
        return None
    peak3 = max(last3)
    decay = series[-1] / peak3 if peak3 > 0 else 0.0

    before = [value for value in series[:-3] if value > 0]
    if len(before) >= 3:
        base = _median(before[-7:])
    else:
        base = _median(series[:-3])
    if not base or base <= 0:
        return None
    jump = recent / base
    if jump > JUMP_HI:
        return None

    need = TARGET_VISITS - visits
    if need <= 0:
        return None
    if jump < JUMP_LO:
        # Flat game: only if holding its recent level for 30 days
        # would nearly reach the target on its own.
        if 30.0 * recent >= FLAT_MIN_RATIO * need:
            return 30.0 * recent / need
        return None

    score = _project(recent, _slope(series)) / need
    if decay < DECAY_MIN:
        # Second chance: a mild dip from the peak is forgiven when
        # the jump is moderate and the projection is very strong.
        if (SC_DECAY_LO <= decay < DECAY_MIN
                and SC_JUMP_LO <= jump <= SC_JUMP_HI
                and score >= SC_MIN_SCORE):
            return score
        return None
    return score


def rank_games(snapshot):
    """Return the ranked list of game ids for one snapshot."""
    if isinstance(snapshot, dict):
        games = snapshot.get("games")
    else:
        games = None
    if not isinstance(games, list):
        return []
    ranked = []
    for game in games:
        if not isinstance(game, dict):
            continue
        try:
            score = score_game(game)
        except Exception:
            continue
        if score is None or score < MIN_SCORE:
            continue
        ranked.append((-score, game["id"]))
    # Best score first; ties broken by id so output is deterministic.
    ranked.sort()
    return [game_id for _, game_id in ranked[:MAX_OUTPUT]]


def main():
    try:
        names = sorted(name for name in os.listdir(INPUT_DIR)
                       if name.endswith(".in"))
    except OSError:
        return 0
    if not names:
        return 0
    case_id = names[0][:-3]
    ranked = []
    try:
        with open(os.path.join(INPUT_DIR, names[0]),
                  "r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
        ranked = rank_games(snapshot)
    except Exception:
        ranked = []
    try:
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        with open(os.path.join(OUTPUT_DIR, case_id + ".out"),
                  "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"ranked": ranked},
                                    separators=(",", ":")) + "\n")
    except OSError:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
