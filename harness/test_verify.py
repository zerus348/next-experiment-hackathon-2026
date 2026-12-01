import json
import unittest

from harness.verify import CONTRACT, verify


class WashCheckTest(unittest.TestCase):
    def setUp(self):
        self.contract = json.loads(CONTRACT.read_text())
        self.result = {
            "protocol": "L1",
            "plate": "TEST-0042",
            "wavelength_nm": 492,
            "readings": {f"{row}{col}": 0.005 for row in "ABCDEFGH" for col in range(1, 13)},
            "mean": 0.005,
            "above_threshold": [],
            "passed": True,
        }

    def report(self):
        return verify("10:00:00Z  RESULT " + json.dumps(self.result), self.contract)

    def test_blank_at_threshold(self):
        report = self.report()
        self.assertTrue(report["result_consistent"])
        self.assertTrue(report["blank_passed"])

    def test_consistent_threshold_failure(self):
        self.result["readings"]["H12"] = 0.008
        self.result.update(mean=(95 * 0.005 + 0.008) / 96, above_threshold=["H12"], passed=False)
        report = self.report()
        self.assertTrue(report["result_consistent"])
        self.assertFalse(report["blank_passed"])
        self.assertEqual(report["above_threshold"], ["H12"])

    def test_inconsistent_mean(self):
        self.result["mean"] = 0.0
        report = self.report()
        self.assertFalse(report["result_consistent"])
        self.assertIn("Reported mean differs", report["errors"][0])
