#!/usr/bin/env python3
"""Validate and export MLS team crosswalk snapshots (CSV & JSON) for CI/GitHub Actions.

Usage:
    python scripts/build_crosswalk.py --check-only
    python scripts/build_crosswalk.py --output-dir dist/crosswalk
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = REPO_ROOT / "src" / "usfootballpy" / "data" / "mls_teams_crosswalk.json"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "dist" / "crosswalk"

REQUIRED_FIELDS = (
    "canonical_id",
    "team_name",
    "abbr",
    "conference",
    "espn_id",
    "asa_id",
    "mlspa_name",
    "reep_id",
)
UNIQUE_FIELDS = ("canonical_id", "team_name", "abbr", "espn_id", "reep_id")
EXPECTED_CLUB_COUNT = 30


def validate_crosswalk(payload: dict[str, Any]) -> list[str]:
    """Validate crosswalk JSON structure and return a list of error messages."""
    errors: list[str] = []
    teams = payload.get("teams")
    if not isinstance(teams, list):
        return ["Top-level 'teams' key must be a list."]

    if len(teams) != EXPECTED_CLUB_COUNT:
        errors.append(
            f"Expected {EXPECTED_CLUB_COUNT} MLS clubs, found {len(teams)}."
        )

    seen: dict[str, set[str]] = {field: set() for field in UNIQUE_FIELDS}

    for idx, team in enumerate(teams):
        if not isinstance(team, dict):
            errors.append(f"Team entry at index {idx} is not an object.")
            continue

        for field in REQUIRED_FIELDS:
            val = team.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append(
                    f"Team index {idx} ({team.get('canonical_id', '?')}) "
                    f"missing non-empty '{field}'."
                )

        if team.get("conference") not in {"Eastern", "Western"}:
            errors.append(
                f"Team {team.get('canonical_id', idx)} has invalid conference "
                f"{team.get('conference')!r}."
            )

        for field in UNIQUE_FIELDS:
            val = str(team.get(field, "")).strip().lower()
            if val in seen[field]:
                errors.append(f"Duplicate value for '{field}': {team.get(field)!r}.")
            elif val:
                seen[field].add(val)

    return errors


def export_snapshots(payload: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    """Write normalized JSON and CSV snapshots of the team crosswalk."""
    output_dir.mkdir(parents=True, exist_ok=True)
    teams = sorted(payload["teams"], key=lambda t: t["canonical_id"])

    json_path = output_dir / "mls_teams_crosswalk.json"
    snapshot_payload = {
        "schema_version": payload.get("schema_version", "0.1.0"),
        "league": payload.get("league", "MLS"),
        "season_effective": payload.get("season_effective", "2025"),
        "club_count": len(teams),
        "teams": teams,
    }
    json_path.write_text(
        json.dumps(snapshot_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    csv_path = output_dir / "mls_teams_crosswalk.csv"
    csv_columns = [
        "canonical_id",
        "team_name",
        "abbr",
        "conference",
        "espn_id",
        "asa_id",
        "asa_id_verified",
        "mlspa_name",
        "reep_id",
        "aliases",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=csv_columns)
        writer.writeheader()
        for team in teams:
            writer.writerow(
                {
                    "canonical_id": team["canonical_id"],
                    "team_name": team["team_name"],
                    "abbr": team["abbr"],
                    "conference": team["conference"],
                    "espn_id": team["espn_id"],
                    "asa_id": team["asa_id"],
                    "asa_id_verified": team.get("asa_id_verified", False),
                    "mlspa_name": team["mlspa_name"],
                    "reep_id": team["reep_id"],
                    "aliases": "|".join(team.get("aliases") or []),
                }
            )

    return json_path, csv_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate and export US soccer entity crosswalk snapshots."
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE,
        help="Path to source mls_teams_crosswalk.json.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Output directory for JSON and CSV snapshots.",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate the source crosswalk without writing snapshot files.",
    )
    args = parser.parse_args(argv)

    payload = json.loads(args.source.read_text(encoding="utf-8"))
    errors = validate_crosswalk(payload)
    if errors:
        print("Crosswalk validation failed:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(
        f"Crosswalk validation passed: {len(payload['teams'])} MLS clubs verified."
    )
    if not args.check_only:
        json_path, csv_path = export_snapshots(payload, args.output_dir)
        print(f"Wrote JSON snapshot: {json_path}")
        print(f"Wrote CSV snapshot:  {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
