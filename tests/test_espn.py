"""Unit tests for usfootballpy.espn using realistic mocked ESPN JSON payloads."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from usfootballpy.espn import (
    ESPNClient,
    extract_shots,
    get_match_summary,
    get_scoreboard,
    get_standings,
    parse_match_summary,
    parse_scoreboard,
    parse_standings,
    resolve_league_slug,
)

SAMPLE_SCOREBOARD_PAYLOAD = {
    "leagues": [{"slug": "usa.1", "name": "Major League Soccer"}],
    "events": [
        {
            "id": "704123",
            "date": "2025-02-23T23:30Z",
            "competitions": [
                {
                    "id": "704123",
                    "date": "2025-02-23T23:30Z",
                    "venue": {"fullName": "Dignity Health Sports Park"},
                    "status": {
                        "type": {
                            "name": "STATUS_FULL_TIME",
                            "state": "post",
                            "shortDetail": "FT",
                            "description": "Full Time",
                        }
                    },
                    "competitors": [
                        {
                            "homeAway": "home",
                            "score": "0",
                            "team": {
                                "id": "187",
                                "displayName": "LA Galaxy",
                                "abbreviation": "LA",
                            },
                        },
                        {
                            "homeAway": "away",
                            "score": "2",
                            "team": {
                                "id": "22529",
                                "displayName": "San Diego FC",
                                "abbreviation": "SD",
                            },
                        },
                    ],
                }
            ],
        },
        {
            "id": "704124",
            "date": "2025-02-24T01:00Z",
            "competitions": [
                {
                    "id": "704124",
                    "date": "2025-02-24T01:00Z",
                    "venue": {"fullName": "Mercedes-Benz Stadium"},
                    "status": {
                        "type": {
                            "name": "STATUS_SCHEDULED",
                            "state": "pre",
                            "shortDetail": "7:00 PM EST",
                        }
                    },
                    "competitors": [
                        {
                            "homeAway": "home",
                            "team": {
                                "id": "18418",
                                "displayName": "Atlanta United FC",
                                "abbreviation": "ATL",
                            },
                        },
                        {
                            "homeAway": "away",
                            "team": {
                                "id": "9720",
                                "displayName": "CF Montréal",
                                "abbreviation": "MTL",
                            },
                        },
                    ],
                }
            ],
        },
    ],
}

SAMPLE_SUMMARY_PAYLOAD = {
    "header": {
        "id": "704123",
        "competitions": [
            {
                "date": "2025-02-23T23:30Z",
                "status": {"type": {"name": "STATUS_FULL_TIME", "state": "post"}},
                "competitors": [
                    {
                        "homeAway": "home",
                        "score": "0",
                        "team": {"id": "187", "displayName": "LA Galaxy"},
                    },
                    {
                        "homeAway": "away",
                        "score": "2",
                        "team": {"id": "22529", "displayName": "San Diego FC"},
                    },
                ],
            }
        ],
    },
    "gameInfo": {
        "venue": {"fullName": "Dignity Health Sports Park"},
        "attendance": 25224,
    },
    "keyEvents": [
        {
            "type": {"text": "Yellow Card"},
            "clock": {"displayValue": "28'"},
            "period": {"number": 1},
            "team": {"id": "187", "displayName": "LA Galaxy"},
            "participants": [
                {"athlete": {"id": "30001", "displayName": "Maya Yoshida"}}
            ],
            "scoringPlay": False,
            "shootingPlay": False,
            "text": "Maya Yoshida (LA Galaxy) is shown the yellow card.",
        },
        {
            "type": {"text": "Goal"},
            "clock": {"displayValue": "52'"},
            "period": {"number": 2},
            "team": {"id": "22529", "displayName": "San Diego FC"},
            "participants": [
                {"athlete": {"id": "20111", "displayName": "Anders Dreyer"}}
            ],
            "coordinate": {"x": 0.89, "y": 0.44},
            "scoringPlay": True,
            "shootingPlay": True,
            "text": "Goal! LA Galaxy 0, San Diego FC 1. Anders Dreyer left footed shot from the center of the box.",
        },
        {
            "type": {"text": "Attempt Saved"},
            "clock": {"displayValue": "67'"},
            "period": {"number": 2},
            "team": {"id": "22529", "displayName": "San Diego FC"},
            "participants": [
                {"athlete": {"id": "198222", "displayName": "Hirving Lozano"}}
            ],
            "coordinate": {"x": 0.84, "y": 0.31},
            "scoringPlay": False,
            "shootingPlay": True,
            "text": "Attempt saved. Hirving Lozano right footed shot from outside the box.",
        },
        {
            "type": {"text": "Goal"},
            "clock": {"displayValue": "90'+3'"},
            "period": {"number": 2},
            "team": {"id": "22529", "displayName": "San Diego FC"},
            "participants": [
                {"athlete": {"id": "20111", "displayName": "Anders Dreyer"}}
            ],
            "coordinate": {"x": 0.91, "y": 0.56},
            "scoringPlay": True,
            "shootingPlay": True,
            "text": "Goal! LA Galaxy 0, San Diego FC 2. Anders Dreyer finishes on the counter.",
        },
    ],
    "rosters": [
        {
            "homeAway": "away",
            "team": {"id": "22529", "displayName": "San Diego FC"},
            "roster": [
                {
                    "athlete": {"id": "198222", "displayName": "Hirving Lozano"},
                    "jersey": "11",
                    "position": {"abbreviation": "F"},
                    "starter": True,
                    "subbedIn": False,
                    "subbedOut": True,
                },
                {
                    "athlete": {"id": "20111", "displayName": "Anders Dreyer"},
                    "jersey": "10",
                    "position": {"abbreviation": "F"},
                    "starter": True,
                    "subbedIn": False,
                    "subbedOut": False,
                },
            ],
        }
    ],
    "boxscore": {
        "teams": [
            {
                "homeAway": "home",
                "team": {"id": "187", "displayName": "LA Galaxy"},
                "statistics": [
                    {"name": "possessionPct", "displayValue": "58.2"},
                    {"name": "totalShots", "displayValue": "11"},
                    {"name": "shotsOnTarget", "displayValue": "3"},
                ],
            },
            {
                "homeAway": "away",
                "team": {"id": "22529", "displayName": "San Diego FC"},
                "statistics": [
                    {"name": "possessionPct", "displayValue": "41.8"},
                    {"name": "totalShots", "displayValue": "14"},
                    {"name": "shotsOnTarget", "displayValue": "6"},
                ],
            },
        ]
    },
}

SAMPLE_STANDINGS_PAYLOAD = {
    "children": [
        {
            "name": "Eastern Conference",
            "standings": {
                "entries": [
                    {
                        "team": {
                            "id": "20232",
                            "displayName": "Inter Miami CF",
                            "abbreviation": "MIA",
                        },
                        "stats": [
                            {"name": "rank", "value": 1},
                            {"name": "gamesPlayed", "value": 34},
                            {"name": "wins", "value": 22},
                            {"name": "ties", "value": 8},
                            {"name": "losses", "value": 4},
                            {"name": "pointsFor", "value": 79},
                            {"name": "pointsAgainst", "value": 49},
                            {"name": "pointDifferential", "value": 30},
                            {"name": "points", "value": 74},
                        ],
                    }
                ]
            },
        },
        {
            "name": "Western Conference",
            "standings": {
                "entries": [
                    {
                        "team": {
                            "id": "22529",
                            "displayName": "San Diego FC",
                            "abbreviation": "SD",
                        },
                        "stats": [
                            {"name": "rank", "value": 1},
                            {"name": "gamesPlayed", "value": 10},
                            {"name": "wins", "value": 7},
                            {"name": "ties", "value": 2},
                            {"name": "losses", "value": 1},
                            {"name": "pointsFor", "value": 21},
                            {"name": "pointsAgainst", "value": 9},
                            {"name": "pointDifferential", "value": 12},
                            {"name": "points", "value": 23},
                        ],
                    }
                ]
            },
        },
    ]
}


def _mock_urlopen_response(payload: dict) -> MagicMock:
    raw = json.dumps(payload).encode("utf-8")
    cm = MagicMock()
    cm.__enter__.return_value = io.BytesIO(raw)
    cm.__exit__.return_value = False
    return cm


class TestESPNParsers(unittest.TestCase):
    def test_resolve_league_slug(self) -> None:
        self.assertEqual(resolve_league_slug("mls"), "usa.1")
        self.assertEqual(resolve_league_slug("NWSL"), "usa.nwsl")
        self.assertEqual(resolve_league_slug("usl"), "usa.usl.1")
        self.assertEqual(resolve_league_slug("usa.1"), "usa.1")

    def test_parse_scoreboard(self) -> None:
        matches = parse_scoreboard(SAMPLE_SCOREBOARD_PAYLOAD, league="usa.1")
        self.assertEqual(len(matches), 2)

        first = matches[0]
        self.assertEqual(first["event_id"], "704123")
        self.assertEqual(first["home_team"], "LA Galaxy")
        self.assertEqual(first["away_team"], "San Diego FC")
        self.assertEqual(first["home_score"], 0)
        self.assertEqual(first["away_score"], 2)
        self.assertEqual(first["status"], "STATUS_FULL_TIME")
        self.assertEqual(first["venue"], "Dignity Health Sports Park")

        second = matches[1]
        self.assertIsNone(second["home_score"])
        self.assertIsNone(second["away_score"])
        self.assertEqual(second["status"], "STATUS_SCHEDULED")

    def test_parse_match_summary_and_extract_shots(self) -> None:
        summary = parse_match_summary(SAMPLE_SUMMARY_PAYLOAD, event_id="704123", league="usa.1")
        self.assertEqual(summary["event_id"], "704123")
        self.assertEqual(summary["header"]["home_team"], "LA Galaxy")
        self.assertEqual(summary["header"]["away_team"], "San Diego FC")
        self.assertEqual(summary["header"]["attendance"], 25224)

        events = summary["events"]
        self.assertEqual(len(events), 4)
        self.assertEqual(events[0]["minute"], 28)
        self.assertFalse(events[0]["is_shot"])
        self.assertFalse(events[0]["is_goal"])

        self.assertEqual(events[1]["minute"], 52)
        self.assertTrue(events[1]["is_shot"])
        self.assertTrue(events[1]["is_goal"])
        self.assertEqual(events[1]["player"], "Anders Dreyer")
        self.assertAlmostEqual(events[1]["x"], 0.89)
        self.assertAlmostEqual(events[1]["y"], 0.44)

        self.assertEqual(events[3]["minute"], 90)
        self.assertEqual(events[3]["clock"], "90'+3'")

        shots = extract_shots(summary)
        self.assertEqual(len(shots), 3)
        self.assertEqual(sum(1 for s in shots if s["is_goal"]), 2)

        self.assertEqual(len(summary["lineups"]), 2)
        self.assertEqual(summary["lineups"][0]["player"], "Hirving Lozano")
        self.assertTrue(summary["lineups"][0]["starter"])
        self.assertTrue(summary["lineups"][0]["subbed_out"])

        self.assertEqual(len(summary["boxscore"]), 2)
        self.assertEqual(summary["boxscore"][1]["stats"]["shotsOnTarget"], "6")

    def test_parse_standings(self) -> None:
        rows = parse_standings(SAMPLE_STANDINGS_PAYLOAD, league="usa.1")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["conference"], "Eastern Conference")
        self.assertEqual(rows[0]["team"], "Inter Miami CF")
        self.assertEqual(rows[0]["points"], 74)
        self.assertEqual(rows[1]["conference"], "Western Conference")
        self.assertEqual(rows[1]["team"], "San Diego FC")
        self.assertEqual(rows[1]["goal_difference"], 12)


class TestESPNClientHTTPAndCache(unittest.TestCase):
    @patch("usfootballpy.espn.urlopen")
    def test_convenience_functions(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.side_effect = [
            _mock_urlopen_response(SAMPLE_SCOREBOARD_PAYLOAD),
            _mock_urlopen_response(SAMPLE_SUMMARY_PAYLOAD),
            _mock_urlopen_response(SAMPLE_STANDINGS_PAYLOAD),
        ]

        matches = get_scoreboard(league="mls", dates="20250223")
        self.assertEqual(len(matches), 2)
        summary = get_match_summary("704123", league="usa.1")
        self.assertEqual(len(summary["events"]), 4)
        standings = get_standings(league="usa.1", season=2025)
        self.assertEqual(len(standings), 2)

        # Verify request URLs
        called_urls = [call.args[0].full_url for call in mock_urlopen.call_args_list]
        self.assertIn("usa.1/scoreboard?dates=20250223", called_urls[0])
        self.assertIn("usa.1/summary?event=704123", called_urls[1])
        self.assertIn("usa.1/standings?season=2025", called_urls[2])

    @patch("usfootballpy.espn.time.sleep", return_value=None)
    @patch("usfootballpy.espn.urlopen")
    def test_retry_on_503_then_succeed(
        self, mock_urlopen: MagicMock, mock_sleep: MagicMock
    ) -> None:
        err = HTTPError(
            url="https://site.api.espn.com/test",
            code=503,
            msg="Service Unavailable",
            hdrs={},
            fp=None,
        )
        mock_urlopen.side_effect = [err, _mock_urlopen_response(SAMPLE_SCOREBOARD_PAYLOAD)]

        client = ESPNClient(max_retries=2, backoff_factor=0.1)
        matches = client.get_scoreboard(league="usa.1")
        self.assertEqual(len(matches), 2)
        self.assertEqual(mock_urlopen.call_count, 2)
        mock_sleep.assert_called_once()

    @patch("usfootballpy.espn.urlopen")
    def test_local_json_cache(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.return_value = _mock_urlopen_response(SAMPLE_SCOREBOARD_PAYLOAD)
        with tempfile.TemporaryDirectory() as tmpdir:
            client = ESPNClient(cache_dir=Path(tmpdir), cache_ttl=3600)
            first = client.get_scoreboard(league="usa.1", dates="20250223")
            second = client.get_scoreboard(league="usa.1", dates="20250223")

            self.assertEqual(first, second)
            self.assertEqual(mock_urlopen.call_count, 1)
            cached_files = list(Path(tmpdir).glob("espn_*.json"))
            self.assertEqual(len(cached_files), 1)


if __name__ == "__main__":
    unittest.main()
