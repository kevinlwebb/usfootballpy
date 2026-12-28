"""US Soccer Entity Resolution & Crosswalk Engine.

Bridges team and player identities across American Soccer Analysis (ASA /
``itscalledsoccer``), ESPN, the MLS Players Association (MLSPA), and Reep
using deterministic normalization and stdlib ``difflib.SequenceMatcher``
fuzzy matching.
"""

from __future__ import annotations

import json
import re
import unicodedata
from difflib import SequenceMatcher
from importlib import resources
from pathlib import Path
from typing import Any, Sequence

_SPECIAL_CHAR_MAP = str.maketrans(
    {
        "ø": "o",
        "Ø": "o",
        "đ": "d",
        "Đ": "d",
        "ł": "l",
        "Ł": "l",
        "ß": "ss",
        "æ": "ae",
        "Æ": "ae",
        "œ": "oe",
        "Œ": "oe",
        "þ": "th",
        "Þ": "th",
    }
)

_SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv", "v", "filho", "neto"})
_PUNCT_RE = re.compile(r"[^\w\s]", flags=re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+")

_PROVIDER_ID_FIELDS: dict[str, str] = {
    "canonical": "canonical_id",
    "espn": "espn_id",
    "asa": "asa_id",
    "mlspa": "mlspa_name",
    "reep": "reep_id",
}

_CACHED_CROSSWALK: list[dict[str, Any]] | None = None


def load_team_crosswalk(path: str | Path | None = None) -> list[dict[str, Any]]:
    """Load the curated MLS team crosswalk JSON.

    Args:
        path: Optional path to a custom crosswalk JSON file. When omitted,
            loads the bundled ``mls_teams_crosswalk.json`` dataset.

    Returns:
        List of team crosswalk dicts (30 MLS clubs in the bundled dataset).
    """
    global _CACHED_CROSSWALK
    if path is None:
        if _CACHED_CROSSWALK is None:
            data_file = resources.files("usfootballpy.data").joinpath("mls_teams_crosswalk.json")
            payload = json.loads(data_file.read_text(encoding="utf-8"))
            _CACHED_CROSSWALK = list(payload["teams"])
        return [dict(team) for team in _CACHED_CROSSWALK]

    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return list(payload["teams"])


def normalize_name(name: str) -> str:
    """Normalize a player or team name for cross-provider matching.

    Operations applied:
    - Converts ``"Last, First"`` format into ``"First Last"`` (unless the
      trailing segment is a generational suffix such as ``"Jr."``).
    - Transliterates special Latin characters (e.g. ``ø``, ``ł``, ``ß``) and
      strips diacritics/accents via Unicode NFKD decomposition.
    - Removes punctuation, collapses whitespace, and lowercases.
    - Strips trailing generational suffixes (``jr``, ``sr``, ``ii``, ``iii``,
      ``iv``, ``v``, ``filho``, ``neto``).
    """
    if not name:
        return ""

    text = name.strip()

    # Handle "Last, First" ordering (common in MLSPA salary tables), while
    # preserving "First Last, Jr." as a suffix rather than flipping order.
    if text.count(",") == 1:
        left, right = (part.strip() for part in text.split(",", 1))
        right_clean = _PUNCT_RE.sub("", right).strip().lower()
        if right_clean and right_clean not in _SUFFIXES and left:
            text = f"{right} {left}"

    text = text.translate(_SPECIAL_CHAR_MAP)
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = _PUNCT_RE.sub(" ", ascii_text).lower()
    tokens = _WHITESPACE_RE.sub(" ", cleaned).strip().split()

    while len(tokens) > 1 and tokens[-1] in _SUFFIXES:
        tokens.pop()

    return " ".join(tokens)


def resolve_team(
    query: str | int,
    *,
    provider: str | None = None,
    crosswalk: Sequence[dict[str, Any]] | None = None,
    threshold: float = 0.82,
) -> dict[str, Any] | None:
    """Resolve any team name, abbreviation, alias, or provider ID to a crosswalk entry.

    Args:
        query: Team name, abbreviation, alias, or provider ID (e.g. ``"San Diego FC"``,
            ``"SDFC"``, ``"22529"``, ``"mls_sd"``, ``"san-diego-fc"``).
        provider: Optional provider hint (``"canonical"``, ``"espn"``, ``"asa"``,
            ``"mlspa"``, or ``"reep"``) to match directly against that provider's field.
        crosswalk: Optional custom crosswalk list; defaults to the bundled 30-club MLS table.
        threshold: Minimum fuzzy similarity score used as a final fallback.

    Returns:
        A copy of the matching team crosswalk dict, or ``None`` if no match is found.
    """
    if query is None:
        return None
    raw_query = str(query).strip()
    if not raw_query:
        return None

    teams = list(crosswalk) if crosswalk is not None else load_team_crosswalk()
    lower_query = raw_query.lower()
    norm_query = normalize_name(raw_query)

    # 1. Provider-scoped exact match when provider is explicitly specified.
    if provider is not None:
        field = _PROVIDER_ID_FIELDS.get(provider.strip().lower(), provider.strip())
        for team in teams:
            val = team.get(field)
            if val is not None and str(val).strip().lower() == lower_query:
                return dict(team)
        if field == "mlspa_name":
            for team in teams:
                if normalize_name(str(team.get("mlspa_name", ""))) == norm_query:
                    return dict(team)
        return None

    # 2. Exact ID / abbreviation match across all providers.
    id_fields = ("canonical_id", "espn_id", "asa_id", "reep_id", "abbr")
    for team in teams:
        for field in id_fields:
            val = team.get(field)
            if val is not None and str(val).strip().lower() == lower_query:
                return dict(team)

    # 3. Exact normalized match on team_name, mlspa_name, or aliases.
    for team in teams:
        candidates = [
            team.get("team_name", ""),
            team.get("mlspa_name", ""),
            team.get("abbr", ""),
            *(team.get("aliases") or []),
        ]
        if any(normalize_name(str(cand)) == norm_query for cand in candidates if cand):
            return dict(team)

    # 4. Fuzzy fallback against team names and aliases.
    best_team: dict[str, Any] | None = None
    best_score = 0.0
    for team in teams:
        candidates = [
            team.get("team_name", ""),
            team.get("mlspa_name", ""),
            *(team.get("aliases") or []),
        ]
        for cand in candidates:
            norm_cand = normalize_name(str(cand))
            if not norm_cand:
                continue
            score = SequenceMatcher(None, norm_query, norm_cand).ratio()
            if score > best_score:
                best_score = score
                best_team = team

    if best_team is not None and best_score >= threshold:
        return dict(best_team)
    return None


def _extract_field(record: Any, key: str) -> str:
    if isinstance(record, str):
        return record
    if isinstance(record, dict):
        val = record.get(key)
        return "" if val is None else str(val)
    return str(record)


def _extract_canonical_team(record: Any, team_key: str | None) -> str | None:
    if not team_key or not isinstance(record, dict):
        return None
    raw_team = record.get(team_key)
    if not raw_team:
        return None
    resolved = resolve_team(raw_team)
    return resolved["canonical_id"] if resolved else normalize_name(str(raw_team))


def match_players(
    source_a: Sequence[dict[str, Any] | str],
    source_b: Sequence[dict[str, Any] | str],
    *,
    name_key_a: str = "name",
    name_key_b: str = "name",
    team_key_a: str | None = None,
    team_key_b: str | None = None,
    threshold: float = 0.85,
) -> list[dict[str, Any]]:
    """Match players across two datasets (e.g. ASA, ESPN, MLSPA, Reep).

    Uses a three-tier matching cascade:
    1. ``exact``: Exact raw name match (confidence ``1.0``).
    2. ``normalized``: Exact match after :func:`normalize_name` (confidence ``0.98``).
    3. ``fuzzy``: Best ``difflib.SequenceMatcher`` similarity ``>= threshold``.
       When ``team_key_a`` and ``team_key_b`` are supplied, matching canonical
       teams add a small tie-breaking boost while mismatched teams incur a small
       penalty.
    4. ``unmatched``: No candidate meets ``threshold``.

    Args:
        source_a: Sequence of player dicts or player name strings.
        source_b: Candidate sequence of player dicts or player name strings.
        name_key_a: Dict key for player name in ``source_a`` (default ``"name"``).
        name_key_b: Dict key for player name in ``source_b`` (default ``"name"``).
        team_key_a: Optional dict key for team identifier in ``source_a``.
        team_key_b: Optional dict key for team identifier in ``source_b``.
        threshold: Minimum fuzzy match ratio in ``[0.0, 1.0]`` (default ``0.85``).

    Returns:
        List of match result dicts, one per element in ``source_a``, with keys:
        ``source_a``, ``source_b``, ``match_type``, ``confidence``.
    """
    b_entries: list[dict[str, Any]] = []
    exact_index: dict[str, list[dict[str, Any]]] = {}
    norm_index: dict[str, list[dict[str, Any]]] = {}

    for rec_b in source_b:
        raw_b = _extract_field(rec_b, name_key_b).strip()
        norm_b = normalize_name(raw_b)
        team_b = _extract_canonical_team(rec_b, team_key_b)
        entry = {"record": rec_b, "raw": raw_b, "norm": norm_b, "team": team_b}
        b_entries.append(entry)
        if raw_b:
            exact_index.setdefault(raw_b, []).append(entry)
        if norm_b:
            norm_index.setdefault(norm_b, []).append(entry)

    def _pick_best_candidate(
        candidates: list[dict[str, Any]], team_a: str | None
    ) -> dict[str, Any]:
        if team_a is not None and len(candidates) > 1:
            for cand in candidates:
                if cand["team"] == team_a:
                    return cand
        return candidates[0]

    results: list[dict[str, Any]] = []
    for rec_a in source_a:
        raw_a = _extract_field(rec_a, name_key_a).strip()
        norm_a = normalize_name(raw_a)
        team_a = _extract_canonical_team(rec_a, team_key_a)

        # Tier 1: Exact raw name match
        if raw_a and raw_a in exact_index:
            chosen = _pick_best_candidate(exact_index[raw_a], team_a)
            results.append(
                {
                    "source_a": rec_a,
                    "source_b": chosen["record"],
                    "match_type": "exact",
                    "confidence": 1.0,
                }
            )
            continue

        # Tier 2: Normalized name match
        if norm_a and norm_a in norm_index:
            chosen = _pick_best_candidate(norm_index[norm_a], team_a)
            results.append(
                {
                    "source_a": rec_a,
                    "source_b": chosen["record"],
                    "match_type": "normalized",
                    "confidence": 0.98,
                }
            )
            continue

        # Tier 3: Fuzzy matching via SequenceMatcher
        best_entry: dict[str, Any] | None = None
        best_score = 0.0
        if norm_a:
            for entry in b_entries:
                if not entry["norm"]:
                    continue
                score = SequenceMatcher(None, norm_a, entry["norm"]).ratio()
                if team_a is not None and entry["team"] is not None:
                    if team_a == entry["team"]:
                        score = min(0.97, score + 0.03)
                    else:
                        score = max(0.0, score - 0.05)
                if score > best_score:
                    best_score = score
                    best_entry = entry

        if best_entry is not None and best_score >= threshold:
            results.append(
                {
                    "source_a": rec_a,
                    "source_b": best_entry["record"],
                    "match_type": "fuzzy",
                    "confidence": round(best_score, 4),
                }
            )
        else:
            results.append(
                {
                    "source_a": rec_a,
                    "source_b": None,
                    "match_type": "unmatched",
                    "confidence": round(best_score, 4),
                }
            )

    return results
