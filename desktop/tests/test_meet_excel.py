import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.meet_excel import import_workbooks, read_workbook, write_workbook


class MeetExcelTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = self.enterContext(get_connection(self.root / "test.sqlite3"))
        run_migrations(self.db)

    def form(self, kind, headers, marks, merged=(), sub=None, category="BOYS"):
        book = Workbook()
        sheet = book.active
        sheet["A4"] = f"GAMES DETAILED ENTRY FORM ({category})"
        sheet["A5"] = "NAME OF THE POLYTECHNIC & CODE: Example, 010"
        for col, value in enumerate(["Sl.No", "NAME OF THE PARTICIPANT", "PIN", *headers], 1):
            sheet.cell(7, col, value)
        for col, value in (sub or {}).items():
            sheet[col+"12"] = value
        sheet["A13"], sheet["B13"], sheet["C13"] = 1, "Example Name", "24010- EC -061"
        for col in marks:
            sheet[col+"13"] = "✓"
        for span in merged:
            sheet.merge_cells(span)
        sheet["A14"] = 2
        sheet["A15"], sheet["B15"] = "Date: ", "Signature"
        book.create_sheet()
        path = self.root / "form.xlsx"
        book.save(path)
        book.close()
        return path, read_workbook(path, kind)

    def test_test_sample_and_demo_rows_are_skipped(self):
        book = Workbook()
        sheet = book.active
        sheet["A4"] = "GAMES DETAILED ENTRY FORM (BOYS)"
        sheet["A5"] = "NAME OF THE POLYTECHNIC & CODE: Example, 010"
        for col, value in enumerate(["Sl.No", "NAME OF THE PARTICIPANT", "PIN", "Kabaddi"], 1):
            sheet.cell(7, col, value)
        sheet.append([])
        sheet["A13"], sheet["B13"], sheet["C13"] = 1, "Valid Student", "24010-CM-001"
        sheet["A14"], sheet["B14"], sheet["C14"] = 2, "M.Y. S Mani Test", "24010-EC-123"
        sheet["A15"], sheet["B15"], sheet["C15"] = 3, "Demo Student", "24010-EC-124"
        sheet["A16"], sheet["B16"], sheet["C16"] = 4, "Sample Student", "24010-EC-125"
        path = self.root / "test-rows.xlsx"
        book.save(path)
        book.close()

        records = read_workbook(path, "Students")[0][1]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["participant_name"], "Valid Student")

    def test_games_and_combined_entry_for_same_pin(self):
        games = self.form("Students", ["Volleyball", "Kho Kho", "Kabaddi", "Ball Badminton",
                                      "Badminton", None, None, "Table Tennis", None, None, "Chess"],
                          "JL", ["H7:J11", "K7:M11", "N7:O12", "J13:K13", "L13:N13"],
                          {"H": "Singles", "I": "Doubles", "K": "Singles", "M": "Doubles"})
        combined = self.form("Students", ["Volleyball", "Kho Kho", "Kabaddi", "Cricket", "Ball Badminton",
                                         "Badminton Singles", "Badminton Doubles", None, "Table Tennis Singles",
                                         None, "Table Tennis Doubles", "Chess", "Chess", "100 Meters"],
                             "IKLMQ", ["M13:O13"])
        self.assertEqual(games[1][0][1][0]["games"], ["Badminton Doubles", "Table Tennis Doubles"])
        self.assertEqual(import_workbooks(self.db, "Students", [games, combined]), (1, 1, 0, 0, []))
        names = {r[0] for r in self.db.execute("""SELECT e.event_name FROM events e
                 JOIN participant_event_preferences p ON p.event_id=e.id""")}
        self.assertEqual(names, {"Badminton Singles", "Badminton Doubles", "Table Tennis Singles",
                                 "Table Tennis Doubles", "100 Metres"})
        self.assertEqual(self.db.execute("SELECT college_code FROM colleges").fetchone()[0], "010")

    def test_table_tennis_singles_and_doubles_remain_distinct(self):
        form = self.form(
            "Students",
            ["Badminton", None, "Table Tennis", None],
            "FG",
            ["D7:E11", "F7:G11"],
            {"D": "Singles", "E": "Doubles", "F": "Singles", "G": "Doubles"},
        )
        self.assertEqual(
            form[1][0][1][0]["games"],
            ["Table Tennis Singles", "Table Tennis Doubles"],
        )

    def test_blank_spacer_column_does_not_inherit_previous_sport(self):
        form = self.form(
            "Students",
            ["Badminton", None, "Table Tennis", None],
            "FG",
            sub={"D": "Singles", "F": "Singles", "G": "Doubles"},
        )
        self.assertEqual(
            form[1][0][1][0]["games"],
            ["Table Tennis Singles", "Table Tennis Doubles"],
        )

    def test_pending_event_report_identifies_student_and_event(self):
        form = self.form("Students", ["Unlisted Local Game"], "D")
        result = import_workbooks(self.db, "Students", [form])
        self.assertEqual(result[:4], (1, 0, 0, 1))
        self.assertEqual(len(result[4]), 1)
        detail = result[4][0]
        self.assertEqual(detail["participant_name"], "Example Name")
        self.assertEqual(detail["source_event_name"], "Unlisted Local Game")
        self.assertIn("no exact active official event", detail["reason"].lower())

    def test_athletics(self):
        form = self.form("Students", ["Tripple jump", "ShotPut", "4X100 Relay", "400 Meters."], "DEFG")
        self.assertEqual(import_workbooks(self.db, "Students", [form]), (1, 0, 0, 0, []))

    def test_staff_ticks(self):
        form = self.form("Staff", ["Badminton", None], "DE", ["D7:E11"], {"D": "Singles", "E": "Doubles"})
        self.assertEqual(import_workbooks(self.db, "Staff", [form, form]), (1, 1, 0, 0, []))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM staff_event_assignments").fetchone()[0], 2)

    def test_staff_catalogue_for_women(self):
        form = self.form("Staff", ["Table Tennis Singles", "Table Tennis Doubles"], "DE", category="WOMEN")
        self.assertEqual(import_workbooks(self.db, "Staff", [form]), (1, 0, 0, 0, []))
        self.assertEqual(self.db.execute("SELECT gender FROM staff_members").fetchone()[0], "Female")

    def test_room_limit_and_export(self):
        path = self.root / "rooms.xlsx"
        book = Workbook()
        book.active.append(["Room Number", "Room Limit"])
        book.active.append(["R-01", 40])
        book.save(path)
        book.close()
        file = path, read_workbook(path, "Rooms")
        self.assertEqual(import_workbooks(self.db, "Rooms", [file, file]), (1, 1, 0, 0, []))
        self.assertEqual(self.db.execute("SELECT capacity FROM accommodation_rooms").fetchone()[0], 40)
        self.assertFalse(self.db.execute("SELECT * FROM room_allocations").fetchall())
        write_workbook(path, "Students", [["010", "Example", "001", "Example Name", "Male", "", "Chess", "PENDING"]])
        self.assertEqual(read_workbook(path, "Students")[0][1][0]["pin_number"], "001")
