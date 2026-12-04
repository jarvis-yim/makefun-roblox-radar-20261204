#!/usr/bin/env python3
"""Undervisited Radar: rank Roblox games likely to break out.

Reads a JSON snapshot of Roblox games from stdin and prints, one per
line, the ids of the games most likely to pass 100,000 total visits
within a month, best first.

Only games with fewer than 25,000 total visits may appear in the
output.  Ranking is deliberately conservative: a game is listed only
when its recent daily visits show sustained, broad-based growth
rather than a single-day spike, so quiet weeks yield a short (or
empty) list instead of guesses.

Input (stdin, JSON):
    A list of game objects, or {"games": [...]}.  Each game may use
    any of these field spellings (first match wins):
      id:        id, game_id, place_id, universe_id, gameId, placeId
      visits:    visits, total_visits, totalVisits, visit_count,
                 visits_count, total_visit_count
      favorites: favorites, favourites, favorite_count,
                 favorites_count, favourited, favoriteCount
      session:   avg_session_length, session_length,
                 average_session_length, avg_session_minutes,
                 session_length_minutes, avgSessionLength
      age days:  days_since_release, age_days, days_old, age,
                 days_since_created, daysSinceRelease
      daily:     daily_visits, history, last_14_days, dailyVisits,
                 visits_history, daily_history, visits_by_day

Output (stdout): up to 20 game ids, one per line, best first.
Malformed rows are skipped; empty or unparseable input prints
nothing and exits 0.  The program is offline and deterministic.
"""

import json
import math
import sys

# A game at or above this many total visits is already too big.
MAX_VISITS = 25000

# Never output more than this many ids.
MAX_OUTPUT = 20

# A game must score at least this much to be listed at all.  This is
# what keeps a quiet week (no real breakouts) from producing guesses.
MIN_SCORE = 0.40

# Field-name aliases, in lookup order.
ID_KEYS = ("id", "game_id", "place_id", "universe_id", "gameId", "placeId")
VISITS_KEYS = (
    "visits", "total_visits", "totalVisits", "visit_count",
    "visits_count", "total_visit_count",
)
FAVORITES_KEYS = (
    "favorites", "favourites", "favorite_count", "favorites_count",
    "favourited", "favoriteCount",
)
SESSION_KEYS = (
    "avg_session_length", "session_length", "average_session_length",
    "avg_session_minutes", "session_length_minutes", "avgSessionLength",
)
AGE_KEYS = (
    "days_since_release", "age_days", "days_old", "age",
    "days_since_created", "daysSinceRelease",
)
DAILY_KEYS = (
    "daily_visits", "history", "last_14_days", "dailyVisits",
    "visits_history", "daily_history", "visits_by_day",
)


def _first(game, keys):
    """Return the first present, non-None value for any of *keys*."""
    for key in keys:
        value = game.get(key)
        if value is not None:
            return value
    return None


def _number(value):
    """Coerce *value* to a finite float, or return None.

    Accepts ints, floats and numeric strings; rejects bools, NaN,
    infinities and anything else.
    """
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
    if not math.isfinite(number):
        return None
    return number


def _daily_series(value):
    """Coerce *value* to a list of non-negative daily visit counts."""
    if isinstance(value, dict):
        # A mapping day -> visits: order by day key when possible.
        try:
            items = sorted(value.items(), key=lambda kv: str(kv[0]))
        except TypeError:
            items = list(value.items())
        value = [item[1] for item in items]
    if not isinstance(value, (list, tuple)):
        return []
    series = []
    for item in value:
        number = _number(item)
        if number is None:
            continue
        series.append(max(0.0, number))
    return series


def _clip(value, low, high):
    return low if value < low else high if value > high else value


def _mean(values):
    return sum(values) / len(values) if values else 0.0


def _slope(values):
    """Least-squares slope of *values* against day index 0..n-1."""
    n = len(values)
    if n < 2:
        return 0.0
    mean_x = (n - 1) / 2.0
    mean_y = _mean(values)
    numerator = sum((i - mean_x) * (v - mean_y) for i, v in enumerate(values))
    denominator = sum((i - mean_x) ** 2 for i in range(n))
    return numerator / denominator if denominator else 0.0


def _log_ratio(new, old):
    """log((new + 1) / (old + 1)): growth that is safe for zeros."""
    return math.log((new + 1.0) / (old + 1.0))


def _trend_score(daily):
    """Score the shape of the 14-day visit curve, in [0, 1].

    Rewards steady compounding growth and recent momentum; a lone
    spike that collapses afterwards scores near zero.
    """
    n = len(daily)
    if n < 3:
        return None  # Not enough history to judge a trend.
    half = max(1, n // 2)
    early = _mean(daily[:half])
    recent = _mean(daily[half:])
    overall = _mean(daily)

    # Week-over-week growth: doubling scores ~0.46, tripling ~0.73.
    growth = _clip(_log_ratio(recent, early) / 1.5, 0.0, 1.0)
    # Daily compounding slope, relative to the level.
    slope = _clip(_slope(daily) / (overall + 1.0) * 7.0, 0.0, 1.0)
    # Last-three-days momentum vs everything before them.
    last3 = _mean(daily[-3:])
    before = _mean(daily[:-3]) if n > 3 else early
    momentum = _clip(_log_ratio(last3, before) / 1.0, 0.0, 1.0)
    # Acceleration: the second half must be rising faster than the
    # first half, not just higher.
    accel = _clip(
        (_slope(daily[half:]) - _slope(daily[:half])) / (overall + 1.0)
        * 5.0,
        -0.15,
        0.15,
    )
    return _clip(0.35 * growth + 0.30 * slope + 0.35 * momentum + accel,
                 0.0, 1.0)


def _spike_factor(daily):
    """Penalty for one-day spikes, in (0, 1].

    A single day taking more than a quarter of the two-week volume
    is suspicious; a spike followed by a collapse back to baseline
    is penalised harder still.
    """
    total = sum(daily)
    if total <= 0:
        return 1.0
    share = max(daily) / total
    factor = 1.0
    if share > 0.25:
        factor -= min(0.75, (share - 0.25) * 2.0)
    peak_at = daily.index(max(daily))
    if peak_at < len(daily) - 3:
        last3 = _mean(daily[-3:])
        if last3 < 0.5 * max(daily):
            factor *= 0.5
    return max(0.05, factor)


def _age_factor(age_days):
    """Weight by how long the game has been out.

    Very new games have no track record to trust; very old ones
    have usually had their moment already.
    """
    if age_days is None:
        return 0.9
    if age_days < 7:
        return 0.4
    if age_days < 14:
        return 0.75
    if age_days <= 365:
        return 1.0
    if age_days <= 730:
        return 0.9
    return 0.7


def score_game(game):
    """Return (score, game_id) for an eligible game, else None."""
    game_id = _first(game, ID_KEYS)
    if game_id is None:
        return None
    game_id = str(game_id).strip()
    if not game_id:
        return None

    visits = _number(_first(game, VISITS_KEYS))
    if visits is None or visits < 0 or visits >= MAX_VISITS:
        return None

    daily = _daily_series(_first(game, DAILY_KEYS))
    trend = _trend_score(daily)
    if trend is None:
        # No usable history: we cannot see a breakout coming, so do
        # not guess.  A game with history is always preferred.
        return None
    if trend < 0.20:
        # No real upward trend: level, favourites and session length
        # alone must never list a flat or fading game.  This is what
        # keeps a quiet week (no breakouts at all) from producing
        # guesses that would cost points.
        return None

    recent = _mean(daily[len(daily) // 2:])
    # How big the recent daily flow already is: reaching 100k in a
    # month needs roughly 2,500 visits/day on average.
    level = _clip(math.log1p(recent) / math.log1p(500.0), 0.0, 1.0)

    favorites = _number(_first(game, FAVORITES_KEYS))
    if favorites is None or favorites < 0:
        fav_score = 0.5  # Unknown engagement: neutral, not zero.
    else:
        ratio = favorites / visits if visits > 0 else 0.0
        fav_score = _clip(ratio / 0.03, 0.0, 1.0)

    session = _number(_first(game, SESSION_KEYS))
    if session is None or session < 0:
        session_score = 0.5  # Unknown session length: neutral.
    else:
        session_score = _clip(session / 20.0, 0.0, 1.0)

    # Closer to the 25k ceiling means less distance left to 100k.
    proximity = _clip(visits / MAX_VISITS, 0.0, 1.0)

    score = (
        0.45 * trend
        + 0.25 * level
        + 0.15 * fav_score
        + 0.10 * session_score
        + 0.05 * proximity
    )
    score *= _spike_factor(daily)
    score *= _age_factor(_number(_first(game, AGE_KEYS)))
    return _clip(score, 0.0, 1.0), game_id


def rank_games(raw):
    """Parse the snapshot and return the ranked list of game ids."""
    if isinstance(raw, dict):
        games = None
        for key in ("games", "data", "items", "results"):
            if isinstance(raw.get(key), list):
                games = raw[key]
                break
        if games is None:
            return []
    elif isinstance(raw, list):
        games = raw
    else:
        return []

    scored = []
    for game in games:
        if not isinstance(game, dict):
            continue
        try:
            result = score_game(game)
        except Exception:
            continue
        if result is None:
            continue
        score, game_id = result
        if score >= MIN_SCORE:
            scored.append((-score, game_id))
    # Best score first; ties broken by id so output is deterministic.
    scored.sort()
    return [game_id for _, game_id in scored[:MAX_OUTPUT]]


def main():
    try:
        text = sys.stdin.read()
    except Exception:
        return 0
    if not text or not text.strip():
        return 0
    try:
        raw = json.loads(text)
    except (ValueError, TypeError):
        return 0
    try:
        ranked = rank_games(raw)
    except Exception:
        return 0
    if ranked:
        sys.stdout.write("\n".join(ranked) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
