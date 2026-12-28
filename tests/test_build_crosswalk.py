"""Unit tests for scripts/build_crosswalk.py validation & snapshot export."""

from __future__ import annotations

import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "build_crosswalk.py"


def _load_build_script():
    spec = importlib.util.spec_from_file_location("build_crosswalk", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestBuildCrosswalkScript(unittest.TestCase):
    def test_check_only_passes_on_bundled_data(self) -> None:
        mod = _load_build_script()
        exit_code = mod.main(["--check-only"])
        self.assertEqual(exit_code, 0)

    def test_export_snapshots_writes_json_and_csv(self) -> None:
        mod = _load_build_script()
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            exit_code = mod.main(["--output-dir", str(out_dir)])
            self.assertEqual(exit_code, 0)

            json_file = out_dir / "mls_teams_crosswalk.json"
            csv_file = out_dir / "mls_teams_crosswalk.csv"
            self.assertTrue(json_file.exists())
            self.assertTrue(csv_file.exists())

            data = json.loads(json_file.read_text(encoding="utf-8"))
            self.assertEqual(data["club_count"], 30)
            self.assertEqual(len(data["teams"]), 30)

            with csv_file.open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 30)
            sd_rows = [r for r in rows if r["canonical_id"] == "mls_sd"]
            self.assertEqual(len(sd_rows), 1)
            self.assertEqual(sd_rows[0]["team_name"], "San Diego FC")


if __name__ == "__main__":
    unittest.main()
