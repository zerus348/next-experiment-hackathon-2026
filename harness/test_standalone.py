import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from harness.check_result import check_result
from harness.generate import generate
from harness.lab import start_or_reconcile
from harness.plan import Criterion, ExperimentPlan, Load, LoadShaker, Mix, Read, Unload, WELLS, validate


class StandaloneTest(unittest.TestCase):
    def plan(self, *, mix=False, wells=None, wavelength=492):
        source = "bioshake" if mix else "bench"
        return ExperimentPlan(
            title="Optical plate test",
            protocol="OPTICAL",
            initial_location=source,
            actions=[
                *([Mix(kind="mix", rpm=500, duration_s=60)] if mix else []),
                Load(kind="load_reader", source=source),
                Read(kind="read_absorbance", wavelength_nm=wavelength, wells=wells or ["A1", "A2"]),
                Unload(kind="unload_reader"),
            ],
            criteria=[Criterion(metric="mean_od", operator="<", target=0.002)],
            threshold_od=None,
        )

    def test_generates_packages_for_distinct_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            mixed = generate(root, "w00-experiment-a", "Mixed", self.plan(mix=True, wells=list(WELLS)))
            direct = generate(root, "w00-experiment-b", "Direct", self.plan())
            self.assertTrue(any(mixed.rglob("phase_01_mix.py")))
            self.assertFalse(any(direct.rglob("phase_01_mix.py")))
            phase = next(direct.rglob("phase_01_read.py")).read_text()
            self.assertIn("WELLS = ['A1', 'A2']", phase)

    def test_bench_to_shaker_transfer_precedes_mixing(self):
        plan = self.plan(mix=True)
        plan.initial_location = "bench"
        plan.actions.insert(0, LoadShaker(kind="load_shaker"))
        with tempfile.TemporaryDirectory() as folder:
            workflow = generate(Path(folder), "w00-experiment-demo", "Demo", plan)
            phase = next(workflow.rglob("phase_01_mix.py")).read_text()
            self.assertLess(phase.index("await operator_confirm"), phase.index("await mix_plate"))
            read_phase = next(workflow.rglob("phase_02_read.py")).read_text()
            self.assertIn("Move the plate from the BioShake", read_phase)

    def test_two_mixes_and_subset_mean(self):
        plan = self.plan(mix=True, wells=["A1", "E1"])
        plan.actions.insert(1, Mix(kind="mix", rpm=300, duration_s=32))
        plan.mean_wells = ["A1"]
        with tempfile.TemporaryDirectory() as folder:
            workflow = generate(Path(folder), "w00-experiment-demo", "Demo", plan)
            phase = next(workflow.rglob("phase_01_mix.py")).read_text()
            self.assertLess(phase.index("rpm=500, duration_s=60"), phase.index("rpm=300, duration_s=32"))
        result = {
            "protocol": "OPTICAL", "plate": "TEST", "wavelength_nm": 492,
            "readings": {"A1": 0.001, "E1": 0.005}, "mean": 0.001, "max": 0.005, "passed": True,
        }
        report = check_result("RESULT " + json.dumps(result), plan)
        self.assertTrue(report["result_consistent"])
        self.assertEqual(report["mean_wells"], ["A1"])
        self.assertEqual(report["metrics"]["max_od"], 0.005)

    def test_invalid_wavelength_is_rejected_offline(self):
        with self.assertRaisesRegex(ValueError, "500 nm is unsupported"):
            validate(self.plan(wavelength=500))

    def test_result_uses_saved_wells_and_mean_criterion(self):
        result = {
            "protocol": "OPTICAL", "plate": "TEST", "wavelength_nm": 492,
            "readings": {"A1": 0.001, "A2": 0.005}, "mean": 0.003, "max": 0.005, "passed": False,
        }
        report = check_result("RESULT " + json.dumps(result), self.plan())
        self.assertTrue(report["result_consistent"])
        self.assertFalse(report["experiment_passed"])
        result["readings"]["A3"] = 0.0
        with self.assertRaisesRegex(ValueError, "Measured wells differ"):
            check_result("RESULT " + json.dumps(result), self.plan())

    def test_reconciles_ambiguous_start_without_posting_again(self):
        api = Mock()
        api.get.return_value = {"data": [{"name": "harness-demo", "id": "existing", "status": "RUNNING"}],
                                "pagination": {"totalCount": 1}}
        with tempfile.TemporaryDirectory() as folder:
            state = {"status": "START_PENDING", "workflow_id": "flow", "run_name": "harness-demo"}
            path = Path(folder)
            with patch("harness.lab.subprocess.run") as deploy:
                self.assertEqual(start_or_reconcile(api, path, state), "existing")
            deploy.assert_not_called()
            api.post.assert_not_called()
            self.assertEqual(json.loads((path / "state.json").read_text())["run_id"], "existing")
