import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.meet_excel import import_workbooks, read_workbook, write_workbook


class MeetExcelTests(unittest.TestCase):
    def test_k_only_skips_missing_dob(self):
        from ipsgm.services.student_service import StudentService
        path, _ = self.form("Students", ["Kabaddi"], ["D"])
        rows = read_workbook(path, "Students", student_format="K")
        import_workbooks(self.db, "Students", [(path, rows)])
        student = self.db.execute("SELECT * FROM students").fetchone()
        self.assertIsNone(student["date_of_birth"])
        service = StudentService(self.db)
        self.assertTrue(service.approve_student(student["id"]))
        self.db.execute("UPDATE students SET dob_optional=0")
        import_workbooks(self.db, "Students", [(path, rows)])
        self.assertEqual(self.db.execute("SELECT dob_optional FROM students").fetchone()[0], 1)
        self.db.execute("UPDATE students SET date_of_birth='1990-01-01'")
        with self.assertRaisesRegex(ValueError, "21 or below"):
            service.approve_student(student["id"])
        entries = self.entry_sheet([["010 - Example", "Chess", "26010-EC-004", "Ravi"]])
        import_workbooks(self.db, "Students", [entries])
        sid = self.db.execute("SELECT id FROM students WHERE participant_name='Ravi'").fetchone()[0]
        with self.assertRaisesRegex(ValueError, "Date of birth is required"):
            service.approve_student(sid)

    def test_student_format_choice(self):
        path, sheets = self.entry_sheet([["010 - Andhra Polytechnic", "Chess", "24010-EC-061", "Ravi"]])
        self.assertEqual(read_workbook(path, "Students", student_format="A"), sheets)
        with self.assertRaisesRegex(ValueError, "Choose A"):
            read_workbook(path, "Students", student_format="K")
        detailed, _ = self.form("Students", ["Kabaddi"], ["D"])
        with self.assertRaisesRegex(ValueError, "choose K"):
            read_workbook(detailed, "Students", student_format="A")

    def test_k_forms_merge_same_student(self):
        files = []
        for title, headers, marks in (
            ("ATHELETICS", ["100 Meters", "Tripple jump", "High Jump"], ["✓", "X", 0]),
            ("GAMES", ["Table Tennis", None, "Chess"], ["Yes", 1, "No"]),
        ):
            book = Workbook()
            sheet = book.active
            sheet["A4"] = title + " DETAILED ENTRY FORM (BOYS)"
            sheet["A5"] = "NAME OF THE POLYTECHNIC & CODE: Andhra Polytechnic, 010"
            for col, value in enumerate(["Sl.No", "NAME OF THE PARTICIPANT", "PIN", *headers], 1):
                sheet.cell(7, col, value)
            if title == "GAMES":
                sheet.merge_cells("D7:E11")
                sheet["D12"], sheet["E12"] = "Singles", "Doubles"
            sheet.append([1, "Ravi", "24010-EC-061", *marks])
            sheet.append(["Date:", "Signature"])
            book.create_sheet()
            path = self.root / f"{title}.xlsx"
            book.save(path)
            files.append((path, read_workbook(path, "Students", student_format="K")))
        self.assertEqual(files[0][1][0][1][0]["sports"], ["100 Meters", "Triple Jump"])
        self.assertEqual(files[1][1][0][1][0]["games"], ["Table Tennis Singles", "Table Tennis Doubles"])
        self.assertEqual(import_workbooks(self.db, "Students", files)[:4], (1, 1, 0, 0))
        self.assertEqual(self.db.execute("SELECT COUNT(DISTINCT event_id) FROM participant_event_preferences").fetchone()[0], 4)

    def test_aliases_and_reimport_add_only_distinct_events(self):
        from ipsgm.services.meet_excel import review_student_rows
        def entry(label):
            return ["010 - Andhra Polytechnic", label, "26EC001", "Arun", "01/01/2008"]
        files = [self.entry_sheet([entry(name) for name in ("100M", "100 Metres", "100 metres", "Volleyball")])]
        review_student_rows(self.db, files)
        self.assertIn("repeated event", files[0][1][0][1][1]["review"])
        import_workbooks(self.db, "Students", files)
        files = [self.entry_sheet([entry("100 Meters"), entry("volley ball"), entry("Long Jump")])]
        import_workbooks(self.db, "Students", files)
        import_workbooks(self.db, "Students", files)
        self.assertEqual(self.db.execute("SELECT count(*) FROM students").fetchone()[0], 1)
        self.assertEqual(tuple(self.db.execute("""SELECT count(*), count(distinct event_id)
            FROM participant_event_preferences""").fetchone()), (3, 3))

    def test_review_flags_other_college_and_blocks_changed_dob(self):
        from ipsgm.services.meet_excel import review_student_rows
        base = ["010 - Andhra Polytechnic", "Chess", "26EC001", "Arun", "01/01/2008"]
        import_workbooks(self.db, "Students", [self.entry_sheet([base])])
        files = [self.entry_sheet([[base[0], "100M", *base[2:4], "02/01/2008"],
                                   ["011 - Another College", *base[1:]]])]
        review_student_rows(self.db, files)
        first, second = files[0][1][0][1]
        self.assertTrue(first["skip_conflict"])
        self.assertIn("DOB conflict", first["review"])
        self.assertIn("010, 011", second["review"])
        self.assertEqual(import_workbooks(self.db, "Students", files)[:3], (1, 1, 1))
        self.assertEqual(self.db.execute("SELECT count(*) FROM participant_event_preferences").fetchone()[0], 2)
        self.assertEqual(self.db.execute("SELECT count(distinct college_id) FROM students").fetchone()[0], 2)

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
        self.assertEqual(names, {"Badminton(Single)", "Badminton(Double)", "Table Tennis(Single)",
                                 "Table Tennis(Double)", "100 Metres"})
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
        write_workbook(path, "Students", [["010", "Example", "001", "Example Name", "0987654321", "2008-03-12", "ECE", "III", "", "Chess", "PENDING"]])
        sheets = read_workbook(path, "Students")
        self.assertEqual(sheets[0][1][0]["pin_number"], "001")
        import_workbooks(self.db, "Students", [(path, sheets)])
        saved = self.db.execute("SELECT branch_department, year_of_study FROM students WHERE pin_number='001'").fetchone()
        self.assertEqual(tuple(saved), ("ECE", "III"))

    def entry_sheet(self, rows):
        from ipsgm.services.meet_excel import write_entry_template
        from openpyxl import load_workbook
        path = self.root / "entries.xlsx"
        write_entry_template(path)
        book = load_workbook(path)
        self.assertEqual(list(next(book.active.values)), [
            "College Name and Code", "Event Name", "Student PIN", "Student Full Name",
            "Date of Birth", "Branch / Department", "Year of Study", "Mobile Number", "Remarks",
        ])
        for row in rows:
            book.active.append(row)
        book.save(path)
        book.close()
        sheets = read_workbook(path, "Students")
        for _, records in sheets:
            for row in records:
                row["gender"] = "Male"
        return path, sheets

    def test_boys_entry_names_and_mobile_text(self):
        events = [
            "Volleyball", "Kabaddi", "Kho-Kho", "Badminton(Single)", "Badminton(Double)",
            "Ball Badminton", "Table Tennis(Single)", "Table Tennis(Double)", "Chess",
            "100 Metres", "200 Metres", "400 Metres", "800 Metres", "1500 Metres",
            "Long Jump", "High Jump", "Shot Put", "Javelin", "Discus",
            "100mx4 Relay", "400mx4 Relay",
        ]
        entries = self.entry_sheet([
            ["010 - Andhra Polytechnic", event, f"24010-EC-{i:03}", f"Player {i}",
             "", "", "", "0123456789.0" if i else 9876543210.0]
            for i, event in enumerate(events)
        ])
        result = import_workbooks(self.db, "Students", [entries])
        self.assertEqual(result[:4], (21, 0, 0, 0))
        matched = self.db.execute("""
            SELECT e.event_name FROM participant_event_preferences p
            JOIN students s ON s.id=p.student_id JOIN events e ON e.id=p.event_id
            ORDER BY s.pin_number
        """)
        self.assertEqual([r[0] for r in matched], events)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(DISTINCT event_id) FROM participant_event_preferences"
        ).fetchone()[0], 21)
        self.assertEqual({r[0] for r in self.db.execute("SELECT mobile FROM students")},
                         {"0123456789", "9876543210"})

    def test_one_row_per_event(self):
        from datetime import date
        base = ["010 - Andhra Polytechnic", "Kabaddi", "24010- EC -061", "Arun Kumar",
                date(2007, 2, 3), "ECE", "III", "0987654321", "Team captain"]
        sprint = [base[0], "100 Meters", "24010-EC-061", base[3], "03/02/2007", "", "", "", "Track"]
        other = ["011 - Another College", "Chess", base[2], "Other Student"]
        entries = self.entry_sheet([base, sprint, sprint, other])
        self.assertEqual(import_workbooks(self.db, "Students", [entries])[:4], (2, 0, 0, 0))
        self.assertEqual(import_workbooks(self.db, "Students", [entries])[:4], (0, 2, 0, 0))
        row = self.db.execute("""SELECT s.*, c.name FROM students s JOIN colleges c ON c.id=s.college_id
                                  WHERE c.college_code='010'""").fetchone()
        self.assertEqual(row["name"], "Andhra Polytechnic")
        self.assertEqual(row["pin_number"], "24010-EC-061")
        self.assertEqual(row["date_of_birth"], "2007-02-03")
        self.assertEqual(row["branch_department"], "ECE")
        self.assertEqual(row["year_of_study"], "III")
        self.assertEqual(row["mobile"], "0987654321")
        self.assertNotIn("remarks", row.keys())
        self.assertNotIn("remarks", entries[1][0][1][0])
        labels = self.db.execute("SELECT source_event_name FROM participant_event_preferences WHERE student_id=?",
                                 (row["id"],)).fetchall()
        self.assertEqual({r[0] for r in labels}, {"Games: Kabaddi", "Sports: 100 Meters"})

    def test_entry_errors_show_source_row(self):
        row = ["010 - Andhra Polytechnic", "Kabaddi", "24010-CM-001", "Arun"]
        for invalid in [["Missing code", *row[1:]], [*row, "31/02/2006"], [row[0], "", *row[2:]]]:
            with self.subTest(row=invalid), self.assertRaisesRegex(ValueError, "Students, row 2"):
                self.entry_sheet([invalid])
        entries = self.entry_sheet([[*row, "01/02/2007"], [*row, "02/02/2007"]])
        with self.assertRaisesRegex(ValueError, "row 3: conflicting date of birth"):
            import_workbooks(self.db, "Students", [entries])
        self.db.rollback()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM colleges").fetchone()[0], 0)

    def test_skipping_name_conflict_excludes_that_event(self):
        from unittest.mock import patch
        from ipsgm.ui.qt_excel import _resolve_student_name_conflicts
        entries = self.entry_sheet([
            ["010 - Andhra Polytechnic", "Chess", "24010-EC-061", "Arun Kumar"],
            ["010 - Andhra Polytechnic", "Kabaddi", "24010-EC-061", "Other Student"],
        ])
        with patch("ipsgm.ui.qt_excel._resolve_name_conflict", return_value="skip"):
            _resolve_student_name_conflicts(None, self.db, [entries])
        self.assertEqual(import_workbooks(self.db, "Students", [entries])[:3], (1, 1, 1))
        events = self.db.execute("SELECT source_event_name FROM participant_event_preferences").fetchall()
        self.assertEqual([r[0] for r in events], ["Games: Chess"])

    def test_room_import_does_not_require_gender_options(self):
        from unittest.mock import Mock, patch
        from ipsgm.ui.qt_excel import import_excel, QFileDialog, QMessageBox
        path = self.root / "room-list.xlsx"
        write_workbook(path, "Rooms", [["B01", 12, "MIXED"]])
        parent = Mock()
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(path)], "")), \
                patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                patch.object(QMessageBox, "information"), patch.object(QMessageBox, "warning") as warning, \
                patch("ipsgm.ui.qt_excel.get_connection", return_value=self.db):
            import_excel(parent, "Rooms")
        warning.assert_not_called()
        parent.refresh.assert_called_once()
        self.assertEqual(self.db.execute("SELECT capacity FROM accommodation_rooms").fetchone()[0], 12)
