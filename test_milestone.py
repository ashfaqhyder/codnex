"""Focused smoke checks for the local classifier milestone; uses only stdlib unittest."""
import io
import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi import UploadFile

import service
import local_model
from training_data import grouped_split, load_examples


class MilestoneWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.previous_db = service.DB
        service.DB = Path(self.temporary.name) / "reports.sqlite3"

    def tearDown(self):
        service.DB = self.previous_db
        self.temporary.cleanup()

    def test_mixed_project_keeps_static_coverage_and_marks_missing_model(self):
        old_directory = os.environ.get("CODE_QUALITY_MODEL_DIR")
        old_runtime, old_error = local_model._RUNTIME, local_model._LOAD_ERROR
        os.environ["CODE_QUALITY_MODEL_DIR"] = str(Path(self.temporary.name) / "absent-model")
        local_model._RUNTIME = local_model._LOAD_ERROR = None
        try:
            rows = service.project_report("mixed.zip", Path("examples/mixed.zip").read_bytes())
        finally:
            if old_directory is None:
                os.environ.pop("CODE_QUALITY_MODEL_DIR", None)
            else:
                os.environ["CODE_QUALITY_MODEL_DIR"] = old_directory
            local_model._RUNTIME, local_model._LOAD_ERROR = old_runtime, old_error
        by_name = {row["file"]: row for row in rows}
        self.assertEqual(by_name["scores.py"]["status"], "Analyzed")
        self.assertTrue(by_name["scores.py"]["growth"])
        self.assertEqual(by_name["scores.py"]["function_coverage"]["status"], "complete")
        self.assertEqual(by_name["scores.py"]["ai"]["status"], "weights_missing")
        self.assertEqual(by_name["match.js"]["function_coverage"]["status"], "complete")
        self.assertEqual(by_name["broken.js"]["status"], "Incomplete")
        self.assertEqual(by_name["broken.js"]["function_coverage"]["status"], "syntax_error")
        self.assertEqual(by_name["notes.txt"]["status"], "Skipped")
        self.assertEqual(by_name["notes.txt"]["ai"]["status"], "unsupported")

    def test_supported_file_without_functions_is_explicitly_covered(self):
        row = service.analyze_file("constants.py", b"RETRY_LIMIT = 3\n")
        self.assertEqual(row["status"], "Analyzed")
        self.assertEqual(row["function_coverage"]["status"], "no_functions")
        self.assertEqual(row["ai"]["status"], "not_run")
        self.assertFalse(row["model_predictions"])

    def test_upload_and_retrieval_keep_new_and_existing_report_shapes(self):
        uploaded = UploadFile(filename="sample.py", file=io.BytesIO(b"def add(a, b):\n    return a + b\n"))
        report = service.create_report(uploaded)
        fetched = service.get_report(report["id"])
        self.assertEqual(fetched["id"], report["id"])
        self.assertIn("model_predictions", fetched["files"][0])
        legacy = {"id": "legacy", "files": [{"file": "old.py", "language": "Python", "status": "Analyzed",
                  "findings": [], "metrics": [], "growth": [], "source": "", "notices": [], "coverage": []}]}
        with closing(service.database()) as connection:
            connection.execute("INSERT INTO reports VALUES (?, ?)", ("legacy", json.dumps(legacy)))
            connection.commit()
        self.assertEqual(service.get_report("legacy"), legacy)

    def test_grouped_split_has_no_related_example_leakage(self):
        records = load_examples("data/starter_defects.json")
        train, evaluation = grouped_split(records, eval_fraction=0.5, seed=17)
        train_groups = {item["group_id"] for item in train}
        evaluation_groups = {item["group_id"] for item in evaluation}
        self.assertFalse(train_groups & evaluation_groups)
        for group_id in {item["group_id"] for item in records}:
            members = [item for item in records if item["group_id"] == group_id]
            self.assertTrue(all(item in train for item in members) or all(item in evaluation for item in members))


if __name__ == "__main__":
    unittest.main(verbosity=2)
