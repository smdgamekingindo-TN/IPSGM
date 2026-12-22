"""Exercise mobile registration on a temporary database under Xvfb."""
from tempfile import TemporaryDirectory

from mobile.main import IPSGMMobileApp
from ipsgm.services.college_service import CollegeService
from kivy.uix.spinner import Spinner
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
        for show in (app.show_colleges, app.show_students, app.show_staff):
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


if __name__ == "__main__":
    main()
