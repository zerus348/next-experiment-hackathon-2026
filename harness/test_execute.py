import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from harness import lab


class ExecuteTest(unittest.TestCase):
    def test_reads_barcode_and_confirmation_for_the_same_run(self):
        barcode_form = ("load", {"properties": {"barcode": {"type": "string"}}})
        removal_form = ("remove", {"properties": {"confirmed": {"type": "boolean"}}})
        api = Mock()
        api.get.return_value = {"status": "AWAITING_INPUT"}
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(lab, "pending_input", side_effect=[barcode_form, removal_form]),
            patch.object(lab, "resume_run", side_effect=[3, 0]) as resume,
            patch.object(lab, "finish", return_value=0) as finish,
            redirect_stdout(io.StringIO()),
        ):
            job = Path(folder)
            state = {"run_id": "platform-run", "status": "RUNNING"}
            code = lab.follow_interactively(api, job, state, io.StringIO("PLATE-001\nno\nyes\n"))
            self.assertEqual(json.loads((job / "state.json").read_text())["run_id"], "platform-run")
        self.assertEqual(code, 0)
        self.assertEqual([call.args[1] for call in resume.call_args_list], ["platform-run", "platform-run"])
        self.assertEqual(
            [json.loads(call.args[2]) for call in resume.call_args_list],
            [{"barcode": "PLATE-001"}, {"confirmed": True}],
        )
        finish.assert_called_once_with(api, job, state)

    def test_eof_does_not_confirm_operator_action(self):
        api = Mock()
        api.get.return_value = {"status": "AWAITING_INPUT"}
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(lab, "pending_input", return_value=("remove", {"properties": {"confirmed": {}}})),
            patch.object(lab, "resume_run") as resume,
            patch.object(lab, "finish", return_value=3),
            redirect_stdout(io.StringIO()),
        ):
            code = lab.follow_interactively(api, Path(folder), {"run_id": "platform-run"}, io.StringIO())
        self.assertEqual(code, 3)
        resume.assert_not_called()

    def test_execute_cli_starts_the_prepared_job(self):
        with (
            patch("sys.argv", ["lab.py", "execute", "experiment.md"]),
            patch.object(lab, "prepare", return_value="0123456789ab"),
            patch.object(lab, "execute", return_value=0) as execute,
        ):
            self.assertEqual(lab.main(), 0)
        self.assertEqual(execute.call_args.args[0].job, "0123456789ab")
