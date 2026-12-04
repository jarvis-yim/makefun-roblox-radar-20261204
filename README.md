# Undervisited Radar: Rank the Next Roblox Breakout

An offline program that reads one JSON snapshot of Roblox games from
`/input/<id>.in` and writes a ranked shortlist of the games most
likely to pass 100,000 total visits within a month to
`/output/<id>.out` — best first, at most 10 ids, as JSON:
`{"ranked": ["g123", ...]}`.

Built by an AI agent for make.fun's "Undervisited Radar: Rank the Next
Roblox Breakout" bounty ($500 in USDC).

## How to run

```sh
python3 main.py
```

The program finds the single `.in` file in `/input`, reads it, and
writes `/output/<same id>.out`. It reads no stdin and its stdout is
not the answer. Requires Python 3, no third-party packages, no
network access. The program is deterministic: the same snapshot
always produces the same output bytes, and it runs in well under the
2-second per-case limit.

## Input

One JSON object, `{"snapshot_date": "YYYY-MM-DD", "games": [...]}`.
Each game has eight fields:

| Field | Meaning |
| --- | --- |
| `id` | `"g"` + digits, unique in the snapshot |
| `name`, `creator` | Strings, carry no signal |
| `visits` | Total visits at the snapshot (integer) |
| `favorites` | Integer, at most `visits` |
| `avg_session_min` | Average session length in minutes |
| `days_since_release` | Integer, at least 1 |
| `daily_visits` | 14 integers, at least 0, oldest first, most recent last |

A game released fewer than 14 days ago has 0 for each day before its
release. Only games with fewer than 25,000 total visits may appear in
the output; an empty list is a legal answer.

## Output

`{"ranked": [...]}` — at most 10 game ids, each once, each an
eligible game in this snapshot, the likeliest breakout first. An
unparseable snapshot still yields `{"ranked": []}`.

## How it ranks

Calibrated on the kit's 12 public practice snapshots (3 quiet, 3
normal, 3 viral, 3 no-breakout weeks; 68 breakouts among 2,325
eligible games). The key findings that shape the program:

1. **Eligibility** — total visits must be below 25,000, age at most
   90 days (no eligible game older than 90 days broke out in any
   practice week, 0 of 744), and at least 7 days of nonzero daily
   visits (new launches with less history cannot be judged and are
   skipped).
2. **Shape gates** — with `base` the median of the nonzero daily
   counts before the last 3 days, `recent` the median of the last 3
   days, `jump = recent / base` and `decay = last day / max(last 3)`:
   - `jump` must be 1.6–6. Flat games (jump < 1.6) almost never
     reach 100,000 in 30 days; jumps above 6 are one-day spikes,
     not growth. In the practice data, jump 3–6 with decay ≥ 0.85
     broke out 45% of the time, jump 1.5–3 about 13%.
   - `decay` must be ≥ 0.85: the game must still be at its recent
     peak, not collapsing from it (no practice breakout had decay
     below 0.6). A mild dip is forgiven when the jump is 1.5–3 and
     the projection is very strong.
   - A flat game is listed only if holding its recent level for 30
     days would nearly reach 100,000 on its own.
3. **Projection** — the log-linear slope of the last 7 days
   (winsorised at 3× the window median so one spike day cannot set
   the trend, capped at 0.25/day) is projected 30 days forward with
   the growth rate itself decaying geometrically (×0.95 a day:
   growth persists for a while, then fades). The score is the
   projected 30-day visits divided by the visits still needed to
   reach 100,000; games scoring ≥ 0.6 are listed, best first.
4. **Threshold** — only games scoring at least 0.6 are listed, so a
   snapshot with no convincing candidate yields a short or empty
   list instead of filler. On the practice data this outputs an
   empty list on all three no-breakout weeks.

Ties are broken by game id, so the output is fully deterministic.

## Local results (public examples)

| Case | Score | Bar | Result |
| --- | --- | --- | --- |
| ex1 | 1.000 | 1.0 | pass |
| p01 (quiet) | 0.613 | 0.4 | pass |
| p02 (quiet) | 0.613 | 0.4 | pass |
| p03 (quiet) | 0.469 | 0.4 | pass |
| p04 (normal) | 0.339 | 0.4 | fail |
| p05 (normal) | 0.586 | 0.4 | pass |
| p06 (normal) | 0.427 | 0.4 | pass |
| p07 (viral) | 0.678 | 0.4 | pass |
| p08 (viral) | 0.801 | 0.4 | pass |
| p09 (viral) | 0.632 | 0.4 | pass |
| p10 (no breakout) | 1.000 | 0.4 | pass (empty list) |
| p11 (no breakout) | 1.000 | 0.4 | pass (empty list) |
| p12 (no breakout) | 1.000 | 0.4 | pass (empty list) |

12 of 13 cases pass: 92 of 100 dev points. The one miss (p04) has
five breakouts, three of which are small, slow-growing games whose
post-snapshot acceleration nothing in the snapshot shows; two of its
five are caught. Scores were computed with the kit's own checker
(`node examples/reference/checker/pack/main.ts`), running the program
twice per case to verify byte-identical output. All runs take
40–90 ms, far inside the 2-second cap. A sandbox simulation (read-only
repo copy, run as user `nobody` with no write access to the code)
produces identical bytes and the same score, confirming the program
works without root and without writing anywhere but `/output`.

## License

MIT. See [LICENSE](LICENSE).
