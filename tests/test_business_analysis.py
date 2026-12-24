import unittest
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.business_analysis import _welch_comparison


class WelchComparisonTests(unittest.TestCase):
    def test_constant_baseline_covariate_is_reported_as_not_estimable(self):
        result = _welch_comparison(
            np.zeros(20),
            np.zeros(18),
            bootstrap_replicates=50,
            rng=np.random.default_rng(20260928),
        )

        self.assertIsNone(result["welch_p_value"])
        self.assertEqual(result["welch_95_percent_confidence_interval"], [0.0, 0.0])
        self.assertEqual(result["bootstrap_95_percent_confidence_interval"], [0.0, 0.0])
        self.assertIsNone(result["cohens_d"])


if __name__ == "__main__":
    unittest.main()
