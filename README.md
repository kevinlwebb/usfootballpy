# usfootballpy

[![PyPI version](https://img.shields.io/pypi/v/usfootballpy.svg)](https://pypi.org/project/usfootballpy/)
[![Python versions](https://img.shields.io/pypi/pyversions/usfootballpy.svg)](https://pypi.org/project/usfootballpy/)
[![CI](https://github.com/kevinlwebb/usfootballpy/actions/workflows/ci.yml/badge.svg)](https://github.com/kevinlwebb/usfootballpy/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/kevinlwebb/usfootballpy/blob/main/notebooks/quickstart.ipynb)

Native Python client for US soccer (**MLS**, **NWSL**, **USL Championship**) play-by-play, shot-location, scoreboard, and standings data from ESPN's free public JSON endpoints — plus a US-soccer entity ID crosswalk bridging **ASA (`itscalledsoccer`) ↔ ESPN ↔ MLSPA ↔ Reep**.

![usfootballpy Architecture & Verified 30-Club MLS Crosswalk](https://raw.githubusercontent.com/kevinlwebb/usfootballpy/main/assets/mls_crosswalk_preview.svg)

Inspired by [`sportsdataverse/usfootballR`](https://github.com/sportsdataverse/usfootballR), built with zero required runtime dependencies (pure Python standard library `urllib` + `difflib`) and optional `pandas` DataFrame output.

## Installation

```bash
# Core package (zero third-party dependencies)
pip install usfootballpy

# With optional pandas DataFrame support
pip install "usfootballpy[pandas]"
```

Requires **Python 3.10+**.

## Quickstart

### 1. ESPN MLS / NWSL / USL Scoreboard & Standings

```python
from usfootballpy import get_scoreboard, get_standings

# League aliases ("mls", "nwsl", "usl") or ESPN slugs ("usa.1", "usa.nwsl", "usa.usl.1")
matches = get_scoreboard(league="usa.1", dates="20250301")
for m in matches:
    print(f"{m['away_team']} @ {m['home_team']}: {m['away_score']}-{m['home_score']} ({m['status']})")

# NWSL standings
nwsl_table = get_standings(league="usa.nwsl", season=2025)
```

Pass `as_df=True` to any `get_*` or `extract_shots` call (when `pandas` is installed) to return DataFrames directly.

### 2. Match Play-by-Play & Shot-Location Extraction

```python
from usfootballpy import ESPNClient, extract_shots

# Optional local JSON caching + polite retry/backoff
client = ESPNClient(cache_dir=".cache/espn", cache_ttl=3600)

summary = client.get_match_summary(event_id="704123", league="usa.1")
shots = extract_shots(summary)

for shot in shots:
    print(
        f"{shot['minute']}' | {shot['team']} | {shot['player']} | "
        f"x={shot['x']}, y={shot['y']} | goal={shot['is_goal']}"
    )
```

Each match summary returns:
- `header`: match metadata (teams, scores, venue, attendance, status)
- `events`: structured play-by-play records (`minute`, `clock`, `period`, `type`, `team`, `player`, `x`, `y`, `is_shot`, `is_goal`, `text`)
- `lineups`: starting XI and substitution records
- `boxscore`: team-level match statistics

### 3. ASA ↔ ESPN ↔ MLSPA ↔ Reep Entity Crosswalk

```python
from usfootballpy import resolve_team, match_players, normalize_name

# Resolve any of the 30 MLS clubs (including San Diego FC) across providers
sd = resolve_team("SDFC")
print(sd["canonical_id"], sd["espn_id"], sd["mlspa_name"], sd["reep_id"])
# -> mls_sd 22529 San Diego FC san-diego-fc

# Diacritic / suffix / "Last, First" normalization
assert normalize_name("Miguel Almirón") == "miguel almiron"
assert normalize_name("Lozano, Hirving") == "hirving lozano"

# Cross-provider player matching (deterministic + stdlib fuzzy SequenceMatcher)
espn_players = [
    {"name": "Miguel Almirón", "team": "Atlanta United FC", "espn_id": "204011"},
    {"name": "Hirving Lozano", "team": "San Diego FC", "espn_id": "198222"},
]
mlspa_players = [
    {"name": "Almiron, Miguel", "club": "Atlanta United", "guaranteed_comp": 4000000},
    {"name": "Hirving Lozano Jr.", "club": "San Diego FC", "guaranteed_comp": 7633333},
]

matches = match_players(
    espn_players,
    mlspa_players,
    team_key_a="team",
    team_key_b="club",
)
for row in matches:
    print(row["match_type"], row["confidence"], row["source_a"]["name"], "->", row["source_b"]["name"])
```

### 4. Refreshing / Validating Crosswalk Snapshots

```bash
python scripts/build_crosswalk.py --check-only
python scripts/build_crosswalk.py --output-dir dist/crosswalk
```

## Attribution & Credits

- **[SportsDataverse / `usfootballR`](https://github.com/sportsdataverse/usfootballR)**: Inspiration and design reference for US soccer ESPN data pipelines.
- **[American Soccer Analysis (`itscalledsoccer`)](https://www.americansocceranalysis.com/)**: Advanced US soccer analytics and ASA entity ecosystem.
- **[MLSPA](https://mlsplayers.org/resources/salary-guide)**: Public MLS Players Association salary guide naming conventions.
- **[Reep](https://reep.sport/)**: US soccer analytics & club identifier ecosystem.

## License

MIT License — see [LICENSE](LICENSE).
