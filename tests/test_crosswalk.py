"""Unit tests for usfootballpy.crosswalk entity resolution & player matching."""

from __future__ import annotations

import unittest

from usfootballpy.crosswalk import (
    load_team_crosswalk,
    match_players,
    normalize_name,
    resolve_team,
)


class TestNormalizeName(unittest.TestCase):
    def test_strips_diacritics_and_accents(self) -> None:
        self.assertEqual(normalize_name("Miguel Almirón"), "miguel almiron")
        self.assertEqual(normalize_name("José Martínez"), "jose martinez")
        self.assertEqual(normalize_name("CF Montréal"), "cf montreal")
        self.assertEqual(normalize_name("Søren Kierkegaard"), "soren kierkegaard")

    def test_handles_last_comma_first(self) -> None:
        self.assertEqual(normalize_name("Lozano, Hirving"), "hirving lozano")
        self.assertEqual(normalize_name("Almirón, Miguel"), "miguel almiron")

    def test_strips_suffixes_and_punctuation(self) -> None:
        self.assertEqual(normalize_name("Hirving Lozano Jr."), "hirving lozano")
        self.assertEqual(normalize_name("John Smith, Jr."), "john smith")
        self.assertEqual(normalize_name("D.C. United"), "d c united")
        self.assertEqual(normalize_name("Cucho Hernández III"), "cucho hernandez")

    def test_empty_input(self) -> None:
        self.assertEqual(normalize_name(""), "")
        self.assertEqual(normalize_name("   "), "")


class TestTeamCrosswalk(unittest.TestCase):
    def test_all_30_mls_clubs_loaded_including_san_diego_fc(self) -> None:
        teams = load_team_crosswalk()
        self.assertEqual(len(teams), 30)

        canonical_ids = {t["canonical_id"] for t in teams}
        self.assertEqual(len(canonical_ids), 30)
        self.assertIn("mls_sd", canonical_ids)

        east = [t for t in teams if t["conference"] == "Eastern"]
        west = [t for t in teams if t["conference"] == "Western"]
        self.assertEqual(len(east), 15)
        self.assertEqual(len(west), 15)

    def test_resolve_san_diego_fc_across_providers(self) -> None:
        for query in ("San Diego FC", "SD", "SDFC", "mls_sd", "22529", "san-diego-fc"):
            team = resolve_team(query)
            self.assertIsNotNone(team, f"Failed to resolve {query!r}")
            assert team is not None
            self.assertEqual(team["canonical_id"], "mls_sd")
            self.assertEqual(team["team_name"], "San Diego FC")
            self.assertEqual(team["espn_id"], "22529")

    def test_resolve_diacritics_and_aliases(self) -> None:
        mtl = resolve_team("CF Montreal")
        self.assertIsNotNone(mtl)
        assert mtl is not None
        self.assertEqual(mtl["canonical_id"], "mls_mtl")

        rbny = resolve_team("NYRB")
        self.assertIsNotNone(rbny)
        assert rbny is not None
        self.assertEqual(rbny["canonical_id"], "mls_rbny")

        stl = resolve_team("St Louis CITY SC")
        self.assertIsNotNone(stl)
        assert stl is not None
        self.assertEqual(stl["canonical_id"], "mls_stl")

    def test_resolve_provider_scoped(self) -> None:
        atl = resolve_team("18418", provider="espn")
        self.assertIsNotNone(atl)
        assert atl is not None
        self.assertEqual(atl["canonical_id"], "mls_atl")

        self.assertIsNone(resolve_team("18418", provider="reep"))

    def test_resolve_unknown_returns_none(self) -> None:
        self.assertIsNone(resolve_team("Nonexistent FC 9999"))
        self.assertIsNone(resolve_team(""))


class TestMatchPlayers(unittest.TestCase):
    def test_exact_normalized_fuzzy_and_unmatched(self) -> None:
        source_a = [
            {"name": "Hirving Lozano", "team": "San Diego FC", "id": "a1"},
            {"name": "Miguel Almirón", "team": "Atlanta United FC", "id": "a2"},
            {"name": "Lionel Messi", "team": "Inter Miami CF", "id": "a3"},
            {"name": "Completely Unknown Player", "team": "LAFC", "id": "a4"},
        ]
        source_b = [
            {"name": "Hirving Lozano", "club": "SDFC", "id": "b1"},
            {"name": "Almiron, Miguel", "club": "Atlanta United", "id": "b2"},
            {"name": "Leonel Messi", "club": "Inter Miami", "id": "b3"},
        ]

        matches = match_players(
            source_a,
            source_b,
            team_key_a="team",
            team_key_b="club",
            threshold=0.85,
        )
        self.assertEqual(len(matches), 4)

        self.assertEqual(matches[0]["match_type"], "exact")
        self.assertEqual(matches[0]["confidence"], 1.0)
        self.assertEqual(matches[0]["source_b"]["id"], "b1")

        self.assertEqual(matches[1]["match_type"], "normalized")
        self.assertEqual(matches[1]["confidence"], 0.98)
        self.assertEqual(matches[1]["source_b"]["id"], "b2")

        self.assertEqual(matches[2]["match_type"], "fuzzy")
        self.assertGreaterEqual(matches[2]["confidence"], 0.85)
        self.assertEqual(matches[2]["source_b"]["id"], "b3")

        self.assertEqual(matches[3]["match_type"], "unmatched")
        self.assertIsNone(matches[3]["source_b"])

    def test_team_disambiguation_on_duplicate_names(self) -> None:
        source_a = [{"name": "Alex Silva", "team": "San Diego FC"}]
        source_b = [
            {"name": "Alex Silva", "club": "LA Galaxy", "id": "la_silva"},
            {"name": "Alex Silva", "club": "SDFC", "id": "sd_silva"},
        ]
        matches = match_players(
            source_a, source_b, team_key_a="team", team_key_b="club"
        )
        self.assertEqual(matches[0]["match_type"], "exact")
        self.assertEqual(matches[0]["source_b"]["id"], "sd_silva")

    def test_string_sequence_inputs(self) -> None:
        matches = match_players(
            ["Miguel Almirón", "Anders Dreyer"],
            ["Miguel Almiron", "Anders Dreyer"],
        )
        self.assertEqual(matches[0]["match_type"], "normalized")
        self.assertEqual(matches[1]["match_type"], "exact")


if __name__ == "__main__":
    unittest.main()
