import json
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from harness import lab  # Ensures the repository's shared source is importable.
from harness.composition import PlanReview, PlanReviewFinding, generate, normalize_read_references, validate
from harness.replay import check
from shared.protocol.analysis import linear_fit, quantify, relative_difference_pct


def plan(*nodes):
    return {"version": 2, "title": "Synthetic composition test", "phases": [{"name": "Operation", "steps": list(nodes)}]}


def action(kind, save=None, **args):
    return {"action": kind, "args": args, **({"save": save} if save else {})}


class ComposedPlanTest(unittest.TestCase):
    def test_quote_check_accepts_wrapped_source_quotes(self):
        self.assertTrue(lab.quote_matches_request(
            "‘unloads it at the end’", "The operator unloads it at the end after processing."
        ))

    def test_protocol_review_ignores_paraphrased_requirements(self):
        request = "Put P1 on OUT_1 and CW on OUT_2."
        finding = PlanReviewFinding(
            requirement_quote="unloads it at the end",
            plan_pointer="/phases/0/steps/0",
            planned_behavior="No operator unload is requested.",
            difference="The plan omits an operator action.",
        )
        client = Mock()
        client.responses.parse.return_value = SimpleNamespace(
            status="completed", output_parsed=PlanReview(findings=[finding])
        )
        request_plan = plan({"finish": {"history": {"$ref": "history"}}})
        with patch.object(lab, "UsageLog"):
            review = lab.review_plan(client, "fixture", request, request_plan, Mock())
        self.assertEqual(review.findings, [])

    def test_branch_from_typed_operator_value(self):
        actions = plan(
            action("form", "answer", fields={"allow": "boolean"}, label="approval", prompt="Proceed?"),
            {"if": {"$ref": "answer.allow"}, "then": [{"finish": {"amount": 28}}],
             "else": [{"finish": {"amount": None}}]},
        )
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(generate(Path(folder), "w00-synthetic", "Synthetic", actions).is_dir())
        event = {"action": "form", "output": {"allow": False},
                 "audit": {"step": "approval", "answer": {"allow": False}}}
        log = "OBSERVATION " + json.dumps(event) + '\nRESULT {"amount":null}'
        self.assertTrue(check(log, actions)["result_consistent"])
        self.assertFalse(check(log.replace("null", "28"), actions)["result_consistent"])

    def test_operator_confirm_records_fixed_true_answer(self):
        actions = plan(
            action("confirm", prompt="Load the plate, then confirm.", label="load plate"),
            {"finish": {"operator_steps": {"$ref": "operator_steps"}}},
        )
        validate(actions)
        audit = {
            "step": "load plate", "asked_at": "2026-12-01T10:00:00Z",
            "answered_at": "2026-12-01T10:00:10Z", "answer": {"confirmed": True},
        }
        event = {
            "action": "confirm", "args": {"prompt": "Load the plate, then confirm.", "label": "load plate"},
            "output": {"confirmed": True}, "audit": audit,
        }
        log = "OBSERVATION " + json.dumps(event) + '\nRESULT ' + json.dumps({"operator_steps": [audit]})
        self.assertTrue(check(log, actions)["result_consistent"])
        bad = log.replace('"confirmed": true', '"confirmed": false')
        with self.assertRaisesRegex(ValueError, "must record"):
            check(bad, actions)

    def test_retry_value_is_initialized_when_retry_branch_is_skipped(self):
        actions = plan(
            action("form", "initial", fields={"ready": "boolean"}, label="initial", prompt="Ready?"),
            action("set", "latest", value={"ready": {"$ref": "initial.ready"}}),
            {"if": {"$fn": "not", "args": [{"$ref": "initial.ready"}]}, "then": [
                {"repeat": 2, "until": {"$ref": "latest.ready"}, "do": [
                    action("form", "latest", fields={"ready": "boolean"}, label="retry", prompt="Ready now?")
                ]}
            ], "else": []},
            {"if": {"$fn": "not", "args": [{"$ref": "latest.ready"}]},
             "then": [{"finish": {"stopped": True}}], "else": [{"finish": {"stopped": False}}]},
        )
        validate(actions)

    def test_log_action_records_a_reason_without_changing_result_contract(self):
        message = "The third weighing remained outside the balance tolerance; no spin was started."
        actions = plan(
            action("log", message=message, level="warning"),
            {"finish": {"protocol": "sample", "spin": None}},
        )
        validate(actions)
        event = {
            "action": "log", "args": {"message": message, "level": "warning"},
            "output": {"message": message, "level": "warning"},
        }
        log = "OBSERVATION " + json.dumps(event) + '\nRESULT ' + json.dumps({"protocol": "sample", "spin": None})
        self.assertTrue(check(log, actions)["result_consistent"])

    def test_reading_namespace_is_normalized_before_validation(self):
        actions = plan(
            action("read", "od_map", wells=["A1"], wavelength_nm=492),
            {"finish": {"value": {"$ref": "od_map.readings.A1"}}},
        )
        self.assertEqual(normalize_read_references(actions)["phases"][0]["steps"][1]["finish"]["value"],
                         {"$ref": "od_map.A1"})
        validate(actions)

    def test_validator_rejects_reader_while_carrier_extended(self):
        with self.assertRaisesRegex(ValueError, "retracted carrier"):
            validate(plan(action("extend"), action("read", "data", wells=["A1"], wavelength_nm=492),
                          {"finish": {"readings": {"$ref": "data"}}}))

    def test_robot_reader_load_and_unload_need_no_operator_confirmation(self):
        actions = plan(
            action("inventory", placements={"P1": "IN_1"}),
            action("robot_home"),
            action("robot_move", plate="P1", source="IN_1", destination="BIOSHAKE"),
            action("mix", rpm=500, duration_s=60),
            action("extend"),
            action("robot_move", plate="P1", source="BIOSHAKE", destination="READER"),
            action("retract"),
            action("read", "od_map", wells={"$ref": "all_wells"}, wavelength_nm=492),
            action("extend"),
            action("robot_move", plate="P1", source="READER", destination="OUT_1"),
            action("retract"),
            {"finish": {"readings": {"$ref": "od_map"}, "history": {"$ref": "history"}}},
        )
        validate(actions)

    def test_reserved_runtime_name_has_actionable_validation_error(self):
        with self.assertRaisesRegex(ValueError, "all_wells.*reserved runtime name"):
            validate(plan(action("set", "all_wells", value=["A1"]),
                          {"finish": {"wells": {"$ref": "all_wells"}}}))

    def test_validator_rejects_overlapping_plate_locations(self):
        with self.assertRaisesRegex(ValueError, "destination is occupied"):
            validate(plan(
                action("inventory", placements={"p": "IN_1", "c": "VSPIN_LOADER"}),
                action("robot_home"), action("robot_move", plate="p", source="IN_1", destination="VSPIN_LOADER"),
                {"finish": {"history": {"$ref": "history"}}},
            ))

    def test_vspin_requires_two_buckets(self):
        actions = plan(
            action("inventory", placements={"p": "VSPIN_LOADER"}),
            action("vspin_initialize"),
            action("vspin_load", plate="p", bucket=1),
            action("vspin_spin", speed=1000, duration=30, acceleration=1, deceleration=1),
            {"finish": {"history": {"$ref": "history"}}},
        )
        with self.assertRaisesRegex(ValueError, "plates in both buckets"):
            validate(actions)

    def test_fit_and_independent_sample_thresholds(self):
        readings = {"A1": 0.1, "A2": 0.2, "B1": 0.35, "B2": 0.35}
        fit = linear_fit(readings, {"A1": 10, "A2": 20})
        result = quantify(readings, fit, {"replicate": ["B1", "B2"]}, 10, 30, 20)
        self.assertAlmostEqual(result["replicate"]["conc_ng_ml"], 35)
        self.assertEqual(result["replicate"]["flags"], ["above"])
        self.assertIsNone(relative_difference_pct({"A1": 0}, {"A1": 0}, ["A1"]))

    def test_semantic_review_requests_a_corrected_plan_before_generation(self):
        def response(value):
            body = json.dumps({"status": "ready", "message": "", "plan": plan({"finish": {"amount": value}})})
            return SimpleNamespace(status="completed", output_text=body)

        client = Mock()
        client.responses.create.side_effect = [response(1), response(2)]
        client.responses.parse.side_effect = [
            SimpleNamespace(status="completed", output_parsed=PlanReview(findings=[PlanReviewFinding(
                requirement_quote="Report an amount of 2", plan_pointer="/phases/0/steps/0/finish/amount",
                planned_behavior="The plan reports 1.", difference="Expected 2, not 1.",
            )])),
            SimpleNamespace(status="completed", output_parsed=PlanReview(findings=[])),
        ]
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}),
            patch.object(lab, "OpenAI", return_value=client),
            patch.object(lab, "UsageLog"),
            redirect_stdout(StringIO()),
            redirect_stderr(StringIO()),
        ):
            root = Path(folder)
            request = root / "request.md"
            request.write_text("Report an amount of 2.")
            args = Namespace(source=str(request), model="fixture", key_owner="", display_name=None)
            with patch.object(lab, "ROOT", root), patch.object(lab, "JOBS", root / "jobs"):
                job = lab.prepare(args)
            saved = json.loads((root / "jobs" / job / "plan.json").read_text())
        self.assertEqual(saved["phases"][0]["steps"][0]["finish"]["amount"], 2)
        self.assertIn("Expected 2", client.responses.create.call_args.kwargs["input"][-1]["content"])

    def test_terminal_preserves_explicit_false(self):
        fields = {"weight": {"type": "number"}, "dry": {"type": "boolean"}, "mode": {"enum": ["fast", "slow"]}}
        with patch.object(lab, "pending_input", return_value=("node", {"properties": fields})):
            payload = lab.ask_for_operator(None, "run", StringIO("7.5\nno\nslow\n"))
        self.assertEqual(json.loads(payload), {"weight": 7.5, "dry": False, "mode": "slow"})
