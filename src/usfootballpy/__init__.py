"""usfootballpy: US soccer play-by-play data and multi-provider entity crosswalks."""

from usfootballpy.crosswalk import (
    load_team_crosswalk,
    match_players,
    normalize_name,
    resolve_team,
)
from usfootballpy.espn import (
    ESPNClient,
    LEAGUES,
    extract_shots,
    get_match_summary,
    get_scoreboard,
    get_standings,
    to_dataframe,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "ESPNClient",
    "LEAGUES",
    "get_scoreboard",
    "get_match_summary",
    "get_standings",
    "extract_shots",
    "to_dataframe",
    "load_team_crosswalk",
    "normalize_name",
    "resolve_team",
    "match_players",
]
