"""Regression: the lab engine with default walk-forward config must reproduce rank-v3 (V1) exactly.

Uses the rank-v3 evidence folder (read-only). Skipped when the evidence is not on this machine.
"""
import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from lab import engine

EVIDENCE = (Path(__file__).resolve().parents[3] / "HE_THONG_DATA_TAI_CHINH_TEST" / "output" / "local-ai-review"
            / "rank-100-v3-clean-trained")


@unittest.skipUnless((EVIDENCE / "V1" / "dataset.csv").exists(), "rank-v3 evidence not available")
class RankV3Parity(unittest.TestCase):
    def test_v1_quarter_matches_rank_v3(self):
        panel = pd.read_csv(EVIDENCE / "V1" / "dataset.csv", parse_dates=["cutoff", "target_end", "label_available_at"])
        expected = json.loads((EVIDENCE / "summary.json").read_text(encoding="utf-8"))["V1"]
        cfg = engine.default_config("quarter")
        cfg.update(retrospective_end="2026-09-30", workers=3)
        with tempfile.TemporaryDirectory() as tmp:
            got = engine.run(panel, "quarter", cfg, Path(tmp), log=lambda *_: None)
        self.assertEqual(got["selected"], expected["selected"])
        self.assertEqual(got["challenger"], expected["challenger"])
        self.assertEqual(got["params"], expected["params"])
        self.assertEqual(got["gate"], expected["gate"])
        for part in ("development", "retrospective"):
            for method, metrics in expected[part].items():
                for key, value in metrics.items():
                    if isinstance(value, float):
                        self.assertAlmostEqual(got[part][method][key], value, places=9, msg=f"{part}/{method}/{key}")
                    else:
                        self.assertEqual(got[part][method][key], value, msg=f"{part}/{method}/{key}")


if __name__ == "__main__":
    unittest.main()
