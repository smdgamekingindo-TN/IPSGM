"""Exercise mobile registration on a temporary database under Xvfb."""
from tempfile import TemporaryDirectory

from mobile.main import IPSGMMobileApp
from ipsgm.services.college_service import CollegeService
from kivy.uix.spinner import Spinner
from kivy.uix.checkbox import CheckBox
from kivy.uix.textinput import TextInput


def main():
    with TemporaryDirectory() as directory:
        class TestApp(IPSGMMobileApp):
            @property
            def user_data_dir(self):
                return directory

        app = TestApp()
        root = app.build()
        assert "Dashboard" in app.header.text
        CollegeService().create_college({"college_code": "TEST", "name": "Example College"})
        for show in (app.show_colleges, app.show_staff):
            show()
            fields = {w.hint_text: w for w in root.walk() if isinstance(w, TextInput)}
            assert all("mobile" not in k.lower() and "phone" not in k.lower() for k in fields)
        assert set(fields) == {"Faculty full name"}
        choices = {w.text: w for w in root.walk() if isinstance(w, Spinner)}
        assert not any("OFFICIATING" in str(w.values).upper() for w in choices.values())
        college = choices["Choose college"]
        college.text = college.values[0]
        fields["Faculty full name"].text = "Example Staff"
        next(w for w in root.walk() if getattr(w, "text", "") == "ADD STAFF").dispatch("on_release")
        row, = app.rows("SELECT * FROM staff_members WHERE full_name='Example Staff'")
        assert row["staff_category"] == "PARTICIPATING_FACULTY" and row["mobile"] is None

        def tap(prefix):
            next(w for w in root.walk() if getattr(w, "text", "").startswith(prefix)
                 and hasattr(w, "trigger_action")).dispatch("on_release")

        app.confirm = lambda text, callback: callback()
        app.show_students()
        tap("Add student")
        for w in root.walk():
            if isinstance(w, Spinner):
                w.text = "100 Metres" if "100 Metres" in w.values else w.values[0]
            if isinstance(w, TextInput):
                w.text = {"PIN number": "26AA001", "Participant full name": "Anil Kumar",
                          "Date of birth (DD-MM-YYYY)": "01-04-2008", "Branch / Department": "CME",
                          "Year of study": "II", "Mobile number": "9000000000"}[w.hint_text]
        tap("Save student")
        tap("Anil Kumar")
        next(w for w in root.walk() if isinstance(w, TextInput) and w.hint_text == "PIN number").text = "26AA002"
        tap("Save student")
        student, = app.rows("SELECT * FROM students WHERE pin_number='26AA002'")
        assert student["mobile"] == "9000000000" and student["date_of_birth"] == "2008-04-01"
        assert student["branch_department"] == "CME" and student["year_of_study"] == "II"
        app.show_chest()
        assert any(getattr(w, "text", "") == "Allocate all ready (0)" and w.disabled for w in root.walk())
        app.show_students(state="Pending")
        tap("Anil Kumar")
        tap("Approve")
        assert app.rows("SELECT approval_status FROM students")[0]["approval_status"] == "APPROVED"
        app.show_fees()
        picker = next(w for w in root.walk() if isinstance(w, Spinner))
        picker.text = picker.values[0]
        tap("Anil Kumar")
        assert app.rows("SELECT * FROM payment_records WHERE is_voided=0")
        app.show_chest()
        tap("Allocate all ready (1)")
        assert app.rows("SELECT chest_number FROM students")[0]["chest_number"]
        app.show_fees()
        picker = next(w for w in root.walk() if isinstance(w, Spinner))
        picker.text = picker.values[0]
        tap("Anil Kumar")
        assert not app.rows("SELECT * FROM payment_records WHERE is_voided=0")
        from kivy.clock import Clock
        from ipsgm.database.connection import get_connection
        from ipsgm.services.student_service import StudentService

        def finish_batch():
            for _ in range(25):
                Clock.tick()
                if app.header.text == "Batch results":
                    return
            raise AssertionError("Batch did not finish")

        other = CollegeService().create_college({"college_code": "OTHER", "name": "Other College"})
        with get_connection() as db:
            event = db.execute("SELECT event_id FROM participant_event_preferences LIMIT 1").fetchone()[0]
            for i in range(27):
                sid = StudentService(db).create_student({
                    "college_id": student["college_id"] if i < 26 else other,
                    "pin_number": f"26CM{i:03}", "participant_name": f"Test {i:02}", "gender": "Male",
                    "date_of_birth": None if i == 25 else "2008-04-01"})
                db.execute("""INSERT INTO participant_event_preferences
                    (student_id,source_event_name,event_id,match_status) VALUES (?, '100 Metres', ?, 'MATCHED')""",
                    (sid, event))
        app.show_students()
        picker = next(w for w in root.walk() if isinstance(w, Spinner))
        tap("Select all")
        assert any(getattr(w, "text", "") == "Approve (27)" for w in root.walk())
        picker.text = next(v for v in picker.values if v.startswith("TEST"))
        assert any(getattr(w, "text", "") == "Approve (0)" for w in root.walk())
        tap("Select all")
        check = next(w for w in root.walk() if isinstance(w, CheckBox))
        check.active = not check.active
        assert any(getattr(w, "text", "") == "Approve (25)" for w in root.walk())
        check = next(w for w in root.walk() if isinstance(w, CheckBox))
        check.active = not check.active
        tap("Show more")
        assert sum(w.active for w in root.walk() if isinstance(w, CheckBox)) == 26
        tap("Approve (26)")
        finish_batch()
        assert app.rows("SELECT approval_status FROM students WHERE pin_number='26CM025'")[0]["approval_status"] == "PENDING"
        assert app.rows("SELECT approval_status FROM students WHERE pin_number='26CM026'")[0]["approval_status"] == "PENDING"
        assert app.rows("SELECT count(*) AS n FROM students WHERE approval_status='APPROVED'")[0]["n"] >= 2
        # Use a pre-approved roster for the payment test independently of event quotas.
        with get_connection() as db:
            db.execute("UPDATE students SET approval_status='APPROVED' WHERE pin_number BETWEEN '26CM000' AND '26CM024'")
        app.show_fees(selected_college=student["college_id"])
        tap("Anil Kumar")
        tap("Select all")
        button = next(w for w in root.walk() if getattr(w, "text", "").startswith("Collect ("))
        assert not button.disabled and button.text == "Collect (25)"
        tap("Show more")
        assert sum(w.active for w in root.walk() if isinstance(w, CheckBox)) == 25
        button.dispatch("on_release")
        finish_batch()
        records = app.rows("SELECT notes FROM payment_records WHERE is_voided=0")
        assert len(records) == len({r["notes"] for r in records})
        assert len(records) == len(app.rows("SELECT id FROM students WHERE approval_status='APPROVED'"))
        tap("Back to fees")
        assert next(w for w in root.walk() if getattr(w, "text", "") == "Collect (0)").disabled
        app.show_settings()
        next(w for w in root.walk() if isinstance(w, Spinner) and "State" in w.values).text = "State"
        tap("Save settings")
        assert app.meet.text == "State"


if __name__ == "__main__":
    main()
