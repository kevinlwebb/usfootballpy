"""ESPN public JSON API client for US soccer (MLS, NWSL, USL Championship).

Uses only the Python standard library (``urllib``) so core functionality works
with zero third-party dependencies. Optional ``pandas`` DataFrame conversion
is available via ``as_df=True`` or :func:`to_dataframe`.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

LEAGUES: dict[str, str] = {
    "mls": "usa.1",
    "nwsl": "usa.nwsl",
    "usl": "usa.usl.1",
    "usl_championship": "usa.usl.1",
}

_SITE_API_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
_STANDINGS_API_BASE = "https://site.api.espn.com/apis/v2/sports/soccer"
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_MINUTE_RE = re.compile(r"(\d+)")


def resolve_league_slug(league: str) -> str:
    """Resolve a friendly league alias (e.g. ``'mls'``) to an ESPN league slug."""
    cleaned = league.strip().lower()
    return LEAGUES.get(cleaned, cleaned)


def to_dataframe(records: list[dict[str, Any]]) -> Any:
    """Convert a list of record dicts into a ``pandas.DataFrame``.

    Raises:
        ImportError: If ``pandas`` is not installed.
    """
    try:
        import pandas as pd  # type: ignore[import-not-found]
    except ImportError as exc:
        raise ImportError(
            "pandas is required for DataFrame conversion. "
            "Install it with `pip install usfootballpy[pandas]`."
        ) from exc
    return pd.DataFrame(records)


def _safe_int(value: Any) -> int | None:
    """Convert a value to ``int`` if possible, otherwise return ``None``."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(float(str(value).strip()))
    except (ValueError, TypeError):
        return None


def _safe_float(value: Any) -> float | None:
    """Convert a value to ``float`` if possible, otherwise return ``None``."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def _parse_minute(clock_value: Any) -> int | None:
    """Extract the base integer minute from an ESPN clock display string."""
    if clock_value is None:
        return None
    if isinstance(clock_value, (int, float)):
        return int(clock_value)
    match = _MINUTE_RE.search(str(clock_value))
    return int(match.group(1)) if match else None


def _expand_espn_dates(dates: str | tuple[str, str] | list[str]) -> list[str]:
    """Normalize a single date or date range into ESPN YYYYMMDD date strings.

    ESPN's soccer scoreboard endpoint rejects ``YYYYMMDD-YYYYMMDD`` range
    parameters with HTTP 400, so ranges are expanded into individual days.
    """
    if isinstance(dates, (tuple, list)):
        if len(dates) != 2:
            raise ValueError("Date range tuple/list must contain exactly (start, end).")
        start_raw, end_raw = str(dates[0]), str(dates[1])
    else:
        raw = str(dates).strip()
        if ":" in raw:
            start_raw, end_raw = (part.strip() for part in raw.split(":", 1))
        elif len(raw) == 17 and raw[8] == "-" and raw[:8].isdigit() and raw[9:].isdigit():
            start_raw, end_raw = raw[:8], raw[9:]
        elif len(raw) == 21 and raw[10] == "/" and raw[4] == "-":
            start_raw, end_raw = raw.split("/", 1)
        else:
            cleaned = raw.replace("-", "")
            if len(cleaned) == 8 and cleaned.isdigit():
                return [cleaned]
            return [raw]

    start_d = date.fromisoformat(f"{start_raw.replace('-', '')[:4]}-{start_raw.replace('-', '')[4:6]}-{start_raw.replace('-', '')[6:8]}")
    end_d = date.fromisoformat(f"{end_raw.replace('-', '')[:4]}-{end_raw.replace('-', '')[4:6]}-{end_raw.replace('-', '')[6:8]}")
    if end_d < start_d:
        raise ValueError(f"End date {end_d} is earlier than start date {start_d}.")
    out: list[str] = []
    cur = start_d
    while cur <= end_d:
        out.append(cur.strftime("%Y%m%d"))
        cur += timedelta(days=1)
    return out


class ESPNClient:
    """Polite HTTP client for ESPN's public soccer JSON endpoints.

    Args:
        timeout: Socket timeout in seconds for each HTTP request.
        max_retries: Maximum number of retries on transient errors.
        backoff_factor: Base delay in seconds for exponential backoff.
        cache_dir: Optional directory for local JSON response caching.
        cache_ttl: Optional cache time-to-live in seconds. ``None`` means cached
            files do not expire automatically.
        user_agent: Custom ``User-Agent`` header sent with requests.
    """

    def __init__(
        self,
        *,
        timeout: float = 15.0,
        max_retries: int = 3,
        backoff_factor: float = 0.5,
        cache_dir: str | Path | None = None,
        cache_ttl: int | None = None,
        user_agent: str = "usfootballpy/0.1.0 (+https://github.com/kevinwebb/usfootballpy)",
    ) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.cache_ttl = cache_ttl
        self.user_agent = user_agent

    def _cache_path(self, url: str) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        return self.cache_dir / f"espn_{digest}.json"

    def _read_cache(self, path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        if self.cache_ttl is not None:
            age = time.time() - path.stat().st_mtime
            if age > self.cache_ttl:
                return None
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def _write_cache(self, path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def fetch_json(
        self,
        url: str,
        params: dict[str, str] | None = None,
        *,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Fetch JSON from ``url`` with retry/backoff and optional disk caching."""
        full_url = f"{url}?{urlencode(params)}" if params else url
        cache_path = self._cache_path(full_url) if use_cache else None
        if cache_path is not None:
            cached = self._read_cache(cache_path)
            if cached is not None:
                return cached

        headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json",
        }

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            req = Request(full_url, headers=headers)
            try:
                with urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    data: dict[str, Any] = json.loads(raw)
                    if cache_path is not None:
                        self._write_cache(cache_path, data)
                    return data
            except HTTPError as exc:
                last_error = exc
                if exc.code not in _RETRYABLE_STATUS_CODES or attempt >= self.max_retries:
                    raise
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                delay = (
                    float(retry_after)
                    if retry_after and retry_after.isdigit()
                    else self.backoff_factor * (2**attempt)
                )
                time.sleep(delay)
            except (URLError, TimeoutError) as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    raise
                time.sleep(self.backoff_factor * (2**attempt))

        assert last_error is not None
        raise last_error

    def get_scoreboard(
        self,
        league: str = "usa.1",
        dates: str | tuple[str, str] | None = None,
        *,
        as_df: bool = False,
    ) -> list[dict[str, Any]] | Any:
        """Fetch and normalize ESPN scoreboard matches for a US soccer league.

        Accepts a single date (``"20260221"`` or ``"2026-02-21"``) or a date
        range (``"20260221-20260223"`` or ``("2026-02-21", "2026-02-23")``).
        """
        slug = resolve_league_slug(league)
        url = f"{_SITE_API_BASE}/{slug}/scoreboard"
        if not dates:
            payload = self.fetch_json(url, params=None)
            records = parse_scoreboard(payload, league=slug)
        else:
            day_list = _expand_espn_dates(dates)
            seen: set[str] = set()
            records = []
            for day in day_list:
                payload = self.fetch_json(url, params={"dates": day})
                for rec in parse_scoreboard(payload, league=slug):
                    eid = str(rec.get("event_id") or "")
                    if eid and eid in seen:
                        continue
                    if eid:
                        seen.add(eid)
                    records.append(rec)
        return to_dataframe(records) if as_df else records

    def get_match_summary(
        self,
        event_id: str | int,
        league: str = "usa.1",
        *,
        as_df: bool = False,
    ) -> dict[str, Any]:
        """Fetch and parse an ESPN match summary into events, lineups, and boxscore."""
        slug = resolve_league_slug(league)
        url = f"{_SITE_API_BASE}/{slug}/summary"
        payload = self.fetch_json(url, params={"event": str(event_id)})
        summary = parse_match_summary(payload, event_id=str(event_id), league=slug)
        if as_df:
            return {
                **summary,
                "events": to_dataframe(summary["events"]),
                "lineups": to_dataframe(summary["lineups"]),
                "boxscore": to_dataframe(summary["boxscore"]),
            }
        return summary

    def get_standings(
        self,
        league: str = "usa.1",
        season: int | str | None = None,
        *,
        as_df: bool = False,
    ) -> list[dict[str, Any]] | Any:
        """Fetch and parse conference standings for a US soccer league."""
        slug = resolve_league_slug(league)
        url = f"{_STANDINGS_API_BASE}/{slug}/standings"
        params = {"season": str(season)} if season is not None else None
        payload = self.fetch_json(url, params=params)
        records = parse_standings(payload, league=slug)
        return to_dataframe(records) if as_df else records


def parse_scoreboard(payload: dict[str, Any], league: str = "usa.1") -> list[dict[str, Any]]:
    """Parse raw ESPN scoreboard JSON into a normalized list of match dicts."""
    matches: list[dict[str, Any]] = []
    for event in payload.get("events", []):
        competitions = event.get("competitions") or []
        comp = competitions[0] if competitions else {}
        competitors = comp.get("competitors") or []

        home: dict[str, Any] = {}
        away: dict[str, Any] = {}
        for competitor in competitors:
            side = (competitor.get("homeAway") or "").lower()
            if side == "home":
                home = competitor
            elif side == "away":
                away = competitor

        home_team_obj = home.get("team") or {}
        away_team_obj = away.get("team") or {}
        status_obj = comp.get("status") or event.get("status") or {}
        status_type = status_obj.get("type") or {}
        venue_obj = comp.get("venue") or {}

        matches.append(
            {
                "event_id": str(event.get("id", "")),
                "league": league,
                "date": event.get("date") or comp.get("date"),
                "home_team": home_team_obj.get("displayName") or home_team_obj.get("name"),
                "home_team_id": str(home_team_obj["id"]) if "id" in home_team_obj else None,
                "home_abbr": home_team_obj.get("abbreviation"),
                "away_team": away_team_obj.get("displayName") or away_team_obj.get("name"),
                "away_team_id": str(away_team_obj["id"]) if "id" in away_team_obj else None,
                "away_abbr": away_team_obj.get("abbreviation"),
                "home_score": _safe_int(home.get("score")),
                "away_score": _safe_int(away.get("score")),
                "status": status_type.get("name") or status_type.get("state"),
                "status_detail": status_type.get("shortDetail") or status_type.get("description"),
                "venue": venue_obj.get("fullName"),
            }
        )
    return matches


def _classify_event_flags(event: dict[str, Any], event_type: str) -> tuple[bool, bool]:
    """Determine ``(is_shot, is_goal)`` flags for an ESPN play-by-play event."""
    type_lower = event_type.lower()
    is_goal = bool(event.get("scoringPlay"))
    if not is_goal and "goal" in type_lower:
        non_goal_phrases = ("goal kick", "disallowed", "offside", "no goal", "goal-line")
        if not any(phrase in type_lower for phrase in non_goal_phrases):
            is_goal = True

    is_shot = bool(event.get("shootingPlay")) or is_goal
    if not is_shot:
        shot_keywords = ("shot", "attempt", "penalty", "hit woodwork", "post", "crossbar")
        if any(kw in type_lower for kw in shot_keywords) and "conceded" not in type_lower:
            is_shot = True

    return is_shot, is_goal


def parse_match_summary(
    payload: dict[str, Any],
    *,
    event_id: str | None = None,
    league: str = "usa.1",
) -> dict[str, Any]:
    """Parse raw ESPN match summary JSON into structured events, lineups, and boxscore."""
    header_raw = payload.get("header") or {}
    resolved_event_id = str(event_id or header_raw.get("id") or "")

    # Header metadata
    header_comps = header_raw.get("competitions") or []
    header_comp = header_comps[0] if header_comps else {}
    home_h: dict[str, Any] = {}
    away_h: dict[str, Any] = {}
    for comp_team in header_comp.get("competitors") or []:
        side = (comp_team.get("homeAway") or "").lower()
        if side == "home":
            home_h = comp_team
        elif side == "away":
            away_h = comp_team

    game_info = payload.get("gameInfo") or {}
    venue_info = game_info.get("venue") or header_comp.get("venue") or {}
    status_type = ((header_comp.get("status") or {}).get("type")) or {}

    header = {
        "event_id": resolved_event_id,
        "league": league,
        "date": header_comp.get("date"),
        "home_team": (home_h.get("team") or {}).get("displayName"),
        "away_team": (away_h.get("team") or {}).get("displayName"),
        "home_score": _safe_int(home_h.get("score")),
        "away_score": _safe_int(away_h.get("score")),
        "status": status_type.get("name") or status_type.get("state"),
        "venue": venue_info.get("fullName"),
        "attendance": _safe_int(game_info.get("attendance")),
    }

    # Play-by-play / keyEvents
    raw_events = payload.get("keyEvents") or payload.get("commentary") or []
    events: list[dict[str, Any]] = []
    for idx, raw_ev in enumerate(raw_events, start=1):
        ev_type_obj = raw_ev.get("type") or {}
        ev_type = ev_type_obj.get("text") or ev_type_obj.get("type") or ""
        clock_obj = raw_ev.get("clock") or {}
        clock_display = (
            clock_obj.get("displayValue")
            if isinstance(clock_obj, dict)
            else raw_ev.get("time", {}).get("displayValue")
        )
        team_obj = raw_ev.get("team") or {}
        participants = raw_ev.get("participants") or []
        athlete_obj: dict[str, Any] = {}
        if participants:
            athlete_obj = (participants[0] or {}).get("athlete") or {}
        elif isinstance(raw_ev.get("athlete"), dict):
            athlete_obj = raw_ev["athlete"]

        coord = raw_ev.get("coordinate") or {}
        is_shot, is_goal = _classify_event_flags(raw_ev, ev_type)
        period_obj = raw_ev.get("period") or {}

        events.append(
            {
                "event_id": resolved_event_id,
                "sequence": idx,
                "minute": _parse_minute(clock_display),
                "clock": clock_display,
                "period": _safe_int(
                    period_obj.get("number") if isinstance(period_obj, dict) else period_obj
                ),
                "type": ev_type,
                "team": team_obj.get("displayName") or team_obj.get("name"),
                "team_id": str(team_obj["id"]) if "id" in team_obj else None,
                "player": athlete_obj.get("displayName") or athlete_obj.get("shortName"),
                "player_id": str(athlete_obj["id"]) if "id" in athlete_obj else None,
                "x": _safe_float(coord.get("x")),
                "y": _safe_float(coord.get("y")),
                "is_shot": is_shot,
                "is_goal": is_goal,
                "text": raw_ev.get("text") or raw_ev.get("shortText") or "",
            }
        )

    # Lineups / rosters
    lineups: list[dict[str, Any]] = []
    for roster_group in payload.get("rosters") or []:
        team_obj = roster_group.get("team") or {}
        home_away = roster_group.get("homeAway")
        for entry in roster_group.get("roster") or []:
            athlete = entry.get("athlete") or {}
            pos = entry.get("position") or {}
            lineups.append(
                {
                    "event_id": resolved_event_id,
                    "team": team_obj.get("displayName") or team_obj.get("name"),
                    "team_id": str(team_obj["id"]) if "id" in team_obj else None,
                    "home_away": home_away,
                    "player": athlete.get("displayName") or athlete.get("shortName"),
                    "player_id": str(athlete["id"]) if "id" in athlete else None,
                    "jersey": entry.get("jersey"),
                    "position": pos.get("abbreviation") or pos.get("displayName"),
                    "starter": bool(entry.get("starter", False)),
                    "subbed_in": bool(entry.get("subbedIn", False)),
                    "subbed_out": bool(entry.get("subbedOut", False)),
                }
            )

    # Boxscore team stats
    boxscore: list[dict[str, Any]] = []
    boxscore_raw = payload.get("boxscore") or {}
    for team_box in boxscore_raw.get("teams") or []:
        team_obj = team_box.get("team") or {}
        stats_map: dict[str, Any] = {}
        for stat in team_box.get("statistics") or []:
            key = stat.get("name") or stat.get("label")
            if key:
                stats_map[key] = stat.get("displayValue")
        boxscore.append(
            {
                "event_id": resolved_event_id,
                "team": team_obj.get("displayName") or team_obj.get("name"),
                "team_id": str(team_obj["id"]) if "id" in team_obj else None,
                "home_away": team_box.get("homeAway"),
                "stats": stats_map,
            }
        )

    return {
        "event_id": resolved_event_id,
        "league": league,
        "header": header,
        "events": events,
        "lineups": lineups,
        "boxscore": boxscore,
    }


def extract_shots(summary: dict[str, Any], *, as_df: bool = False) -> list[dict[str, Any]] | Any:
    """Extract shot events (with ``x``, ``y`` coordinates when available) from a match summary."""
    events = summary.get("events") or []
    shots = [ev for ev in events if ev.get("is_shot")]
    return to_dataframe(shots) if as_df else shots


def parse_standings(payload: dict[str, Any], league: str = "usa.1") -> list[dict[str, Any]]:
    """Parse raw ESPN standings JSON into a flat list of conference standing rows."""
    rows: list[dict[str, Any]] = []
    groups = payload.get("children") or []
    if not groups and "standings" in payload:
        groups = [{"name": payload.get("name") or league, "standings": payload["standings"]}]

    for group in groups:
        conference = group.get("name") or group.get("shortName") or ""
        entries = (group.get("standings") or {}).get("entries") or []
        for idx, entry in enumerate(entries, start=1):
            team_obj = entry.get("team") or {}
            stats_by_name: dict[str, Any] = {}
            for stat in entry.get("stats") or []:
                name = stat.get("name")
                if name:
                    stats_by_name[name] = stat.get("value", stat.get("displayValue"))

            rows.append(
                {
                    "league": league,
                    "conference": conference,
                    "rank": _safe_int(stats_by_name.get("rank")) or idx,
                    "team": team_obj.get("displayName") or team_obj.get("name"),
                    "team_id": str(team_obj["id"]) if "id" in team_obj else None,
                    "abbr": team_obj.get("abbreviation"),
                    "games_played": _safe_int(stats_by_name.get("gamesPlayed")),
                    "wins": _safe_int(stats_by_name.get("wins")),
                    "draws": _safe_int(stats_by_name.get("ties")),
                    "losses": _safe_int(stats_by_name.get("losses")),
                    "goals_for": _safe_int(stats_by_name.get("pointsFor")),
                    "goals_against": _safe_int(stats_by_name.get("pointsAgainst")),
                    "goal_difference": _safe_int(stats_by_name.get("pointDifferential")),
                    "points": _safe_int(stats_by_name.get("points")),
                }
            )
    return rows


# Module-level convenience functions using a default ESPNClient.
_DEFAULT_CLIENT = ESPNClient()


def get_scoreboard(
    league: str = "usa.1",
    dates: str | None = None,
    *,
    as_df: bool = False,
    client: ESPNClient | None = None,
) -> list[dict[str, Any]] | Any:
    """Fetch and normalize ESPN scoreboard matches for ``league``."""
    active_client = client or _DEFAULT_CLIENT
    return active_client.get_scoreboard(league=league, dates=dates, as_df=as_df)


def get_match_summary(
    event_id: str | int,
    league: str = "usa.1",
    *,
    as_df: bool = False,
    client: ESPNClient | None = None,
) -> dict[str, Any]:
    """Fetch and parse ESPN match summary (events, lineups, boxscore) for ``event_id``."""
    active_client = client or _DEFAULT_CLIENT
    return active_client.get_match_summary(event_id=event_id, league=league, as_df=as_df)


def get_standings(
    league: str = "usa.1",
    season: int | str | None = None,
    *,
    as_df: bool = False,
    client: ESPNClient | None = None,
) -> list[dict[str, Any]] | Any:
    """Fetch and parse ESPN conference standings for ``league``."""
    active_client = client or _DEFAULT_CLIENT
    return active_client.get_standings(league=league, season=season, as_df=as_df)
