import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.payment_service import PaymentService


class PaymentServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.context = get_connection(Path(self.temp_dir.name) / "payments.sqlite3")
        self.connection = self.context.__enter__()
        run_migrations(self.connection, Path(__file__).resolve().parents[1] / "migrations")
        self.college_id = self.connection.execute(
            """INSERT INTO colleges (college_code,name,student_strength)
               VALUES ('010','Test Polytechnic',100)"""
        ).lastrowid
        self.service = PaymentService(self.connection)

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def _add_participant(self):
        student_id = self.connection.execute(
            """INSERT INTO students
               (college_id,pin_number,participant_name,gender,date_of_birth,
                regular_student,industrial_training,industrial_training_in_academic_schedule)
               VALUES (?,'PIN-001','Student One','Male','2007-05-01',1,0,0)""",
            (self.college_id,),
        ).lastrowid
        self.connection.execute("UPDATE students SET approval_status='APPROVED' WHERE id=?", (student_id,))
        event_id = self.connection.execute(
            "SELECT id FROM events WHERE event_code='game-b-kabaddi'"
        ).fetchone()["id"]
        level_id = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code='REGIONAL'"
        ).fetchone()["id"]
        self.connection.execute(
            """INSERT INTO event_assignments
               (student_id,event_id,competition_level_id,chest_number)
               VALUES (?,?,?,'010-kbd-01')""",
            (student_id,event_id,level_id),
        )

    def test_records_partial_payment_and_returns_receipt(self):
        self._add_participant()
        receipt = self.service.record_payment(
            college_id=self.college_id, charge_code="STUDENT_REGIONAL",
            level_code="REGIONAL", amount="200", payment_method="UPI",
            reference_number="UPI-REF-1",
        )
        self.assertTrue(receipt["receipt_number"].startswith("IPSGM-"))
        summary = self.service.college_summary(
            college_id=self.college_id, competition_level="Regional"
        )
        student_line = next(x for x in summary["lines"] if x["charge_code"]=="STUDENT_REGIONAL")
        self.assertEqual(student_line["due"], 400.0)
        self.assertEqual(student_line["paid"], 200.0)
        self.assertEqual(student_line["balance"], 200.0)

    def test_receipt_remaining_only_includes_eligible_students(self):
        self._add_participant()
        self.service.record_payment(college_id=self.college_id, charge_code="STUDENT_REGIONAL",
                                    level_code="REGIONAL", amount=400)
        payments = self.service.list_all_payments()
        self.assertEqual(self.service.receipt_balance_paise(payments), 0)
        self.connection.execute(
            """INSERT INTO students (college_id,pin_number,participant_name,approval_status)
               VALUES (?,'PIN-002','Student Two','APPROVED')""", (self.college_id,)
        )
        self.assertEqual(self.service.receipt_balance_paise(payments), 0)
        self.connection.execute(
            """INSERT INTO event_assignments(student_id,event_id,competition_level_id,chest_number)
               SELECT (SELECT id FROM students WHERE pin_number='PIN-002'), event_id,
                      competition_level_id,'010-kbd-02' FROM event_assignments LIMIT 1"""
        )
        self.assertEqual(self.service.receipt_balance_paise(payments), 40000)

    def test_101_students_with_two_missing_events(self):
        from ipsgm.services.fee_acknowledgement import build_pages
        self._add_participant()
        self.connection.executemany(
            """INSERT INTO students(college_id,pin_number,participant_name,approval_status)
               VALUES (?,?,?,'APPROVED')""",
            [(self.college_id, f"PIN-{i:03}", f"Student {i}") for i in range(2, 102)],
        )
        ids = [r[0] for r in self.connection.execute("SELECT id FROM students ORDER BY id")]

        def assign(student_ids):
            self.connection.executemany(
                """INSERT INTO event_assignments(student_id,event_id,competition_level_id,chest_number)
                   SELECT ?,event_id,competition_level_id,? FROM event_assignments LIMIT 1""",
                [(sid, f"010-{sid}") for sid in student_ids],
            )

        def pay(sid):
            self.service.record_payment(
                college_id=self.college_id, charge_code="STUDENT_REGIONAL", level_code="REGIONAL",
                amount=400, notes=f"PERSON_PAYMENT|STUDENT|{sid}|REGIONAL",
            )

        assign(ids[1:99])
        self.connection.commit()
        with self.assertRaisesRegex(ValueError, "active event"):
            pay(ids[-1])
        for sid in ids[:99]:
            pay(sid)
        def student_line():
            return build_pages(self.connection, kind="Students only")[0].lines[0]

        self.assertEqual(student_line().count, 99)
        self.assertEqual(student_line().remaining, 0)
        assign(ids[99:])
        self.assertEqual(student_line().remaining, 80000)
        for sid in ids[99:]:
            pay(sid)
        self.assertEqual(student_line().paid_count, 101)
        self.assertEqual(student_line().remaining, 0)

    def test_consolidated_college_receipts(self):
        from ipsgm.services.payment_receipt_pdf_service import PaymentReceiptPDFService
        from functools import partial
        export = partial(PaymentReceiptPDFService.export_colleges, include_institution=True)
        pdf = Path(self.temp_dir.name) / "colleges.pdf"
        with self.assertRaisesRegex(ValueError, "No valid payments"):
            export(self.connection, pdf)
        second = self.connection.execute(
            "INSERT INTO colleges (college_code,name,student_strength) VALUES ('020','Arts & Games',100)"
        ).lastrowid
        for college_id in (self.college_id, self.college_id, second):
            self.service.record_payment(college_id=college_id, charge_code="INSTITUTION_CONTRIBUTION",
                                        amount=10, payment_method="CASH")
        self.assertEqual(export(self.connection, pdf), 2)
        folder = PaymentReceiptPDFService.export_separate(self.connection, self.temp_dir.name, include_institution=True)
        self.assertEqual(len(list(folder.glob("*.pdf"))), 2)
        for file in folder.glob("*.pdf"):
            self.assertTrue(file.read_bytes().startswith(b"%PDF"))
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))
        self.assertEqual(export(self.connection, pdf, second), 1)
        self.connection.execute("UPDATE payment_records SET is_voided=1 WHERE college_id=?", (second,))
        self.assertEqual(export(self.connection, pdf), 1)
        with self.assertRaisesRegex(ValueError, "No valid payments"):
            export(self.connection, pdf, second)

    def test_rejects_payment_above_outstanding(self):
        self._add_participant()
        with self.assertRaisesRegex(ValueError, "exceeds the current outstanding"):
            self.service.record_payment(
                college_id=self.college_id, charge_code="STUDENT_REGIONAL",
                level_code="REGIONAL", amount=401,
            )

    def test_institution_contribution_is_one_time_and_level_independent(self):
        receipt = self.service.record_payment(
            college_id=self.college_id, charge_code="INSTITUTION_CONTRIBUTION",
            amount=100, payment_method="BANK_TRANSFER",
        )
        self.assertTrue(receipt["receipt_number"])
        with self.assertRaisesRegex(ValueError, "one-time, level-independent"):
            self.service.record_payment(
                college_id=self.college_id, charge_code="INSTITUTION_CONTRIBUTION",
                level_code="STATE", amount=100,
            )

    def test_requires_student_strength_for_institution_contribution(self):
        self.connection.execute(
            "UPDATE colleges SET student_strength=NULL WHERE id=?", (self.college_id,)
        )
        with self.assertRaisesRegex(ValueError, "student strength"):
            self.service.record_payment(
                college_id=self.college_id, charge_code="INSTITUTION_CONTRIBUTION",
                amount=100,
            )

    def test_payment_amount_must_be_positive_and_have_at_most_two_decimals(self):
        for amount in (0, -1, "1.001", "not-money"):
            with self.subTest(amount=amount):
                with self.assertRaises(ValueError):
                    self.service.record_payment(
                        college_id=self.college_id, charge_code="STUDENT_REGIONAL",
                        level_code="REGIONAL", amount=amount,
                    )

    def _add_faculty_with_two_events(self):
        from ipsgm.services.staff_service import StaffService

        staff = StaffService(self.connection)
        faculty_id = staff.create_staff(
            college_id=self.college_id, full_name="Faculty One",
            staff_category="PARTICIPATING_FACULTY", gender="Male",
        )
        self.connection.execute(
            "UPDATE staff_members SET approval_status='APPROVED' WHERE id=?",
            (faculty_id,),
        )
        event_ids = [
            self.connection.execute(
                "SELECT id FROM staff_events WHERE event_code=?", (code,)
            ).fetchone()["id"]
            for code in (
                "staff-men-table-tennis-singles",
                "staff-men-badminton-singles",
            )
        ]
        for event_id in event_ids:
            staff.assign_event(
                staff_id=faculty_id, staff_event_id=int(event_id),
                competition_level="REGIONAL",
            )

        return faculty_id

    def test_faculty_fee_is_one_time_per_staff_member_even_with_multiple_events(self):
        faculty_id = self._add_faculty_with_two_events()
        summary = self.service.college_summary(
            college_id=self.college_id, competition_level="Regional"
        )
        faculty_line = next(
            line for line in summary["lines"] if line["charge_code"] == "FACULTY_EVENT"
        )
        self.assertEqual(faculty_line["due"], 500.0)

        receipt = self.service.record_payment(
            college_id=self.college_id, charge_code="FACULTY_EVENT",
            level_code="REGIONAL", amount=500,
            notes=f"PERSON_PAYMENT|STAFF|{faculty_id}|REGIONAL",
        )
        self.assertTrue(receipt["receipt_number"])
        summary = self.service.college_summary(
            college_id=self.college_id, competition_level="Regional"
        )
        faculty_line = next(
            line for line in summary["lines"] if line["charge_code"] == "FACULTY_EVENT"
        )
        self.assertEqual(faculty_line["paid"], 500.0)
        self.assertEqual(faculty_line["balance"], 0.0)

    def test_acknowledgement_options_and_reversal(self):
        from ipsgm.services.fee_acknowledgement import build_pages
        from ipsgm.services.payment_receipt_pdf_service import PaymentReceiptPDFService
        self._add_participant()
        faculty = self._add_faculty_with_two_events()
        student = self.connection.execute("SELECT id FROM students").fetchone()[0]
        marker = f"PERSON_PAYMENT|STUDENT|{student}|REGIONAL"
        for code, amount, notes in [
            ("STUDENT_REGIONAL", 100, marker),
            ("FACULTY_EVENT", 500, f"PERSON_PAYMENT|STAFF|{faculty}|REGIONAL"),
        ]:
            self.service.record_payment(college_id=self.college_id, charge_code=code,
                                        level_code="REGIONAL", amount=amount, notes=notes)
        self.service.record_payment(college_id=self.college_id,
                                    charge_code="INSTITUTION_CONTRIBUTION", amount=100)
        combined, = build_pages(self.connection)
        self.assertEqual([(r.count, r.paid_count, r.remaining) for r in combined.lines],
                         [(1, 0, 30000), (1, 1, 0)])
        with self.assertRaisesRegex(ValueError, "No valid payments"):
            build_pages(self.connection, level="STATE")
        for kind, amount in [("Students only", 10000), ("Staff only", 50000)]:
            receipt, = build_pages(self.connection, kind=kind)
            self.assertEqual([r.paid for r in receipt.lines], [amount])
        options = dict(kind="Separate", include_institution=True)
        students, staff = build_pages(self.connection, **options)
        self.assertEqual([r.paid for r in students.lines], [10000, 10000])
        self.assertEqual([r.paid for r in staff.lines], [50000])
        self.assertNotEqual(students.reference, staff.reference)
        folder = PaymentReceiptPDFService.export_separate(self.connection, self.temp_dir.name, **options)
        self.assertEqual(len(list(folder.glob("*.pdf"))), 2)
        self.service.mark_person_unpaid(self.college_id, marker)
        remaining, = build_pages(self.connection, kind="Separate")
        self.assertEqual(remaining.kind, "Staff only")
        self.assertEqual(build_pages(self.connection)[0].lines[0].remaining, 40000)

    def test_payment_history_is_scoped_to_college_and_level(self):
        self._add_participant()
        self.service.record_payment(
            college_id=self.college_id, charge_code="STUDENT_REGIONAL",
            level_code="REGIONAL", amount=100,
        )
        rows = self.service.list_payments(
            college_id=self.college_id, competition_level="Regional"
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["amount_paise"], 10000)

    def test_mark_person_unpaid_voids_payment_but_keeps_receipt_verifiable(self):
        self._add_participant()
        student_id = self.connection.execute("SELECT id FROM students WHERE college_id=?", (self.college_id,)).fetchone()["id"]
        marker = f"PERSON_PAYMENT|STUDENT|{student_id}|REGIONAL"
        receipt = self.service.record_payment(
            college_id=self.college_id, charge_code="STUDENT_REGIONAL",
            level_code="REGIONAL", amount=400, notes=marker,
        )
        self.assertEqual(self.service.mark_person_unpaid(self.college_id, marker), 1)
        stored = self.service.get_receipt(receipt["receipt_number"])
        self.assertIsNotNone(stored)
        self.assertEqual(stored["is_voided"], 1)
        summary = self.service.college_summary(
            college_id=self.college_id, competition_level="Regional"
        )
        student_line = next(x for x in summary["lines"] if x["charge_code"] == "STUDENT_REGIONAL")
        self.assertEqual(student_line["paid"], 0.0)
        self.assertEqual(student_line["balance"], 400.0)


if __name__ == "__main__":
    unittest.main()
