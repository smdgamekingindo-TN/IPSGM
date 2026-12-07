import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from ipsgm.services.participant_workbook_parser import ParticipantWorkbookParser


class ParticipantWorkbookParserTests(unittest.TestCase):
    def test_detects_nonstandard_headers_and_extracts_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "college.xlsx"
            workbook = Workbook()
            ws = workbook.active
            ws.title = "Athletics Entry"
            ws.append(["29th Meet - College Entry Form"])
            ws.append(["PIN No.", "Name of the Candidate", "DOB", "Sports"])
            ws.append(["26010-CM-001", "Student One", "2007-01-01", "100m"])
            ws.append(["26010-CM-002", "Student Two", "2006-02-02", "Long Jump"])
            workbook.save(path)

            result = ParticipantWorkbookParser().inspect(path)
            sheet = result["sheets"][0]
            self.assertEqual(sheet["header_row"], 2)
            self.assertEqual(sheet["record_count"], 2)
            self.assertEqual(sheet["records"][0]["participant_name"], "Student One")
            self.assertEqual(sheet["records"][0]["pin_number"], "26010-CM-001")
            self.assertEqual(sheet["records"][0]["event_name"], "100m")

    def test_rejects_workbooks_with_too_many_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wide.xlsx"
            workbook = Workbook()
            ws = workbook.active
            ws.cell(row=1, column=101, value="Extra")
            workbook.save(path)
            with self.assertRaisesRegex(ValueError, "100-column import limit"):
                ParticipantWorkbookParser().inspect(path)

    def test_rejects_workbooks_with_too_many_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "long.xlsx"
            workbook = Workbook()
            ws = workbook.active
            ws.cell(row=50001, column=1, value="Beyond limit")
            workbook.save(path)
            with self.assertRaisesRegex(ValueError, "50000-row import limit"):
                ParticipantWorkbookParser().inspect(path)

    def test_rejects_empty_workbook_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "empty.xlsx"
            path.write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "empty"):
                ParticipantWorkbookParser().inspect(path)

    def test_does_not_guess_unknown_columns(self):
        parser = ParticipantWorkbookParser()
        matches = parser.suggest_mappings(["Mystery Column", "Name of Student"])
        self.assertEqual([m.target_field for m in matches], ["participant_name"])


if __name__ == "__main__":
    unittest.main()
