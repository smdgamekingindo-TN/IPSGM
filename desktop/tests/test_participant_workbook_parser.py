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
            self.assertEqual(sheet["records"][0]["sports"], "100m")

    def test_participant_mapping_uses_separate_sports_and_games_fields(self):
        mappings = ParticipantWorkbookParser().suggest_mappings(["Event", "Sports", "Games"])
        targets = {item.target_field for item in mappings}
        self.assertNotIn("event_name", targets)
        self.assertIn("sports", targets)
        self.assertIn("games", targets)

    def test_reconstructs_merged_games_event_headers_and_form_title(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "games-boys.xlsx"
            workbook = Workbook()
            ws = workbook.active
            ws.title = "Sheet1"
            ws.append(["GOVERNMENT OF ANDHRA PRADESH"])
            ws.append(["DEPARTMENT OF HIGHER EDUCATION"])
            ws.append(["29th Regional Level Inter Polytechnic Sports and Games Meet"])
            ws.append(["GAMES DETAILED ENTRY FORM (BOYS)"])
            ws.append(["NAME OF THE POLYTECHNIC & CODE:"])
            ws.append([None, None, None, 1, 2, 3, 4, 5, 6, None, None, 7, None, None, 8])
            ws.append([
                "Sl.No", "NAME OF THE PARTICIPANT", "PIN", "Volleyball",
                "Kho Kho", "Kabaddi", "Cricket", "Ball Badminton", "Badminton",
                None, None, "Table Tennis", None, None, "chess",
            ])
            for _ in range(4):
                ws.append([None] * 15)
            ws.append([None, None, None, None, None, None, None, None,
                       "Singles", "Doubles", None, "Singles", None, "Doubles"])
            ws.append([1, "Student One", "26010CM001", None, None, None, None,
                       None, "✓", None, None, None, "✓"])
            workbook.save(path)

            sheet = ParticipantWorkbookParser().inspect(path)["sheets"][0]
            self.assertEqual(sheet["header_row"], 7)
            self.assertIn("GAMES DETAILED ENTRY FORM (BOYS)", sheet["form_title"])
            event_columns = {item["index"]: item["header"] for item in sheet["event_columns"]}
            self.assertEqual(event_columns[8], "Badminton Singles")
            self.assertEqual(event_columns[9], "Badminton Doubles")
            self.assertEqual(event_columns[11], "Table Tennis Singles")
            self.assertEqual(event_columns[13], "Table Tennis Doubles")

    def test_detects_exact_2026_27_combined_games_and_athletics_form(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "new-format-boys.xlsx"
            workbook = Workbook()
            ws = workbook.active
            ws.title = "Sheet1"
            ws.append(["GOVERNMENT OF ANDHRA PRADESH"])
            ws.append(["DEPARTMENT OF HIGHER EDUCATION"])
            ws.append(["29th Regional Level Inter Polytechnic Sports and Games Meet 2026-27"])
            ws.append(["GAMES AND ATHLETICS DETAILED ENTRY FORM (BOYS)"])
            ws.append(["NAME OF THE POLYTECHNIC & CODE:"])
            ws.append([None, None, None, "D = GAMES", None, None, None, None, None,
                       None, None, None, None, None, None, None, "Q = ATHLETICS"])
            ws.append([None, None, None, 1, 2, 2, 2, 2, 3, None, None, 4, None, None,
                       5, None, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13])
            headers = [
                "Sl.No", "NAME OF THE PARTICIPANT", "PIN", "Volleyball", "Kho Kho",
                "Kabaddi", "Cricket", "Ball Badminton", "Badminton Singles",
                "Badminton Doubles", None, "Table Tennis Singles", None,
                "Table Tennis Doubles", "chess", None, "100 Meters", "200 Meters",
                "400 Meters.", "800 Meters", "1500 Meters", "Long Jump",
                "High Jump", "Tripple jump", "ShotPut", "Discus", "Javelin",
                "4X100 Relay", "4X400 Relay",
            ]
            ws.append(headers)
            for _ in range(5):
                ws.append([None] * 29)
            participant = [None] * 29
            participant[0] = 1
            participant[1] = "Student One"
            participant[2] = "26010CM001"
            participant[3] = "✓"
            participant[6] = "✓"
            participant[8] = "✓"
            participant[11] = "✓"
            participant[16] = "✓"
            participant[21] = "✓"
            participant[27] = "✓"
            ws.append(participant)
            workbook.save(path)

            sheet = ParticipantWorkbookParser().inspect(path)["sheets"][0]
            self.assertEqual(sheet["header_row"], 8)
            self.assertIn("GAMES AND ATHLETICS DETAILED ENTRY FORM (BOYS)", sheet["form_title"])
            event_columns = {item["index"]: item["header"] for item in sheet["event_columns"]}
            self.assertEqual(event_columns[3], "Volleyball")
            self.assertEqual(event_columns[6], "Cricket")
            self.assertEqual(event_columns[8], "Badminton Singles")
            self.assertEqual(event_columns[9], "Badminton Doubles")
            self.assertEqual(event_columns[11], "Table Tennis Singles")
            self.assertEqual(event_columns[13], "Table Tennis Doubles")
            self.assertEqual(event_columns[16], "100 Meters")
            self.assertEqual(event_columns[21], "Long Jump")
            self.assertEqual(event_columns[27], "4X100 Relay")
            self.assertEqual(sheet["records"][0]["participant_name"], "Student One")
            self.assertEqual(sheet["records"][0]["pin_number"], "26010CM001")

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

    def test_manual_header_row_override(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manual-header.xlsx"
            workbook = Workbook()
            ws = workbook.active
            ws.append(["IPSGM Annual Sports Meet", "Registration Form", ""])
            ws.append(["PIN Number", "Participant Name", "College Name"])
            ws.append(["26010-CM-001", "Student One", "Andhra Polytechnic, Kakinada"])
            workbook.save(path)
            result = ParticipantWorkbookParser().inspect(
                path, header_row_overrides={ws.title: 2})
            sheet = result["sheets"][0]
            self.assertEqual(sheet["header_row"], 2)
            self.assertEqual(sheet["source_columns"][0]["header"], "PIN Number")
            self.assertEqual(sheet["record_count"], 1)

    def test_rejects_instruction_rows_without_recognized_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "instructions.xlsx"
            workbook = Workbook()
            ws = workbook.active
            ws.append(["Please fill all columns carefully", "Submit before deadline", ""])
            ws.append(["Random note", "More notes", ""])
            workbook.save(path)
            result = ParticipantWorkbookParser().inspect(path)
            self.assertEqual(result["sheets"][0]["status"], "no_table_detected")

    def test_custom_alias_is_persisted_and_used(self):
        import os
        with tempfile.TemporaryDirectory() as directory:
            old_value = os.environ.get("IPSGM_DATA_DIR")
            os.environ["IPSGM_DATA_DIR"] = directory
            try:
                parser = ParticipantWorkbookParser()
                parser.add_custom_alias("Hall Ticket", "pin_number")
                reloaded = ParticipantWorkbookParser()
                matches = reloaded.suggest_mappings(["Hall Ticket"])
                self.assertEqual(matches[0].target_field, "pin_number")
            finally:
                if old_value is None:
                    os.environ.pop("IPSGM_DATA_DIR", None)
                else:
                    os.environ["IPSGM_DATA_DIR"] = old_value

    def test_record_mapping_uses_column_index_not_duplicate_header_text(self):
        parser = ParticipantWorkbookParser()
        matches = parser.suggest_mappings(["PIN Number", "Name", "Name"])
        rows = [["26010-CM-001", "Correct Student", "Wrong Duplicate"]]
        records = parser._read_records_from_rows(
            rows, matches,
            [
                {"index": 0, "header": "PIN Number"},
                {"index": 1, "header": "Name"},
                {"index": 2, "header": "Name"},
            ],
        )
        self.assertEqual(records[0]["participant_name"], "Correct Student")
        self.assertEqual(records[0]["pin_number"], "26010-CM-001")


if __name__ == "__main__":
    unittest.main()
