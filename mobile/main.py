from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))

from kivy.app import App
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations


class IPSGMMobileApp(App):
    title = "IPSGM"

    def build(self):
        os.environ.setdefault("IPSGM_DATA_DIR", self.user_data_dir)
        self.root_layout = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(10))
        self.header = Label(text="[b]IPSGM[/b]  |  Sports & Games Meet", markup=True,
                            size_hint_y=None, height=dp(48), font_size="20sp",
                            halign="left", valign="middle")
        self.header.bind(size=lambda widget, size: setattr(widget, "text_size", size))
        self.root_layout.add_widget(self.header)
        self.content = BoxLayout(orientation="vertical", spacing=dp(10))
        self.root_layout.add_widget(self.content)
        self.nav = BoxLayout(size_hint_y=None, height=dp(54), spacing=dp(6))
        for title, callback in (("Home", self.show_dashboard), ("Colleges", self.show_colleges),
                                ("Students", self.show_students), ("Events", self.show_events),
                                ("Points", self.show_points)):
            button = Button(text=title, font_size="13sp")
            button.bind(on_release=lambda _button, fn=callback: fn())
            self.nav.add_widget(button)
        self.root_layout.add_widget(self.nav)
        with get_connection() as connection:
            run_migrations(connection)
        self.show_dashboard()
        return self.root_layout

    def set_screen(self, title, widgets):
        self.header.text = f"[b]{title}[/b]"
        self.content.clear_widgets()
        scroll = ScrollView(do_scroll_x=False)
        body = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None, padding=(0, dp(4)))
        body.bind(minimum_height=body.setter("height"))
        for widget in widgets:
            body.add_widget(widget)
        scroll.add_widget(body)
        self.content.add_widget(scroll)

    @staticmethod
    def line(text, height=42):
        label = Label(text=text, size_hint_y=None, height=dp(height), font_size="14sp",
                      halign="left", valign="middle")
        label.bind(size=lambda widget, size: setattr(widget, "text_size", (size[0], None)))
        return label

    def show_dashboard(self, *_):
        with get_connection() as connection:
            counts = [
                ("Colleges", connection.execute("SELECT COUNT(*) FROM colleges WHERE is_active=1").fetchone()[0]),
                ("Participants", connection.execute("SELECT COUNT(*) FROM students WHERE is_active=1").fetchone()[0]),
                ("Event assignments", connection.execute("SELECT COUNT(*) FROM event_assignments WHERE is_active=1").fetchone()[0]),
                ("Recorded results", connection.execute("SELECT COUNT(*) FROM event_result_entries").fetchone()[0]),
            ]
        widgets = [self.line("Competition overview", 44)]
        for name, value in counts:
            widgets.append(self.line(f"{value}   {name}", 64))
        widgets.extend([self.line("Use the navigation bar to manage the competition."),
                        self.line("Your database stays on this device.")])
        self.set_screen("Dashboard", widgets)

    def show_colleges(self, *_):
        search = TextInput(hint_text="Search colleges", multiline=False, size_hint_y=None, height=dp(48))
        results = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(5))
        results.bind(minimum_height=results.setter("height"))
        def refresh(*_):
            results.clear_widgets()
            with get_connection() as connection:
                rows = connection.execute(
                    "SELECT college_code, name, district FROM colleges WHERE is_active=1 "
                    "AND (name LIKE ? OR college_code LIKE ?) ORDER BY name LIMIT 150",
                    (f"%{search.text.strip()}%", f"%{search.text.strip()}%"),
                ).fetchall()
            for row in rows:
                results.add_widget(self.line(f"{row['college_code']}  •  {row['name']}  •  {row['district'] or ''}"))
        search.bind(text=refresh)
        refresh()
        self.set_screen("Colleges", [search, results])

    def show_students(self, *_):
        search = TextInput(hint_text="Search name or PIN", multiline=False,
                           size_hint_y=None, height=dp(48))
        results = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(5))
        results.bind(minimum_height=results.setter("height"))
        def refresh(*_):
            results.clear_widgets()
            with get_connection() as connection:
                rows = connection.execute(
                    "SELECT s.pin_number, s.participant_name, c.college_code "
                    "FROM students s JOIN colleges c ON c.id=s.college_id "
                    "WHERE s.is_active=1 AND (s.participant_name LIKE ? OR s.pin_number LIKE ?) "
                    "ORDER BY s.participant_name LIMIT 150",
                    (f"%{search.text.strip()}%", f"%{search.text.strip()}%"),
                ).fetchall()
            for row in rows:
                results.add_widget(self.line(f"{row['participant_name']}  •  {row['pin_number']}  •  {row['college_code']}"))
        search.bind(text=refresh)
        refresh()
        self.set_screen("Participants", [search, results])

    def show_events(self, *_):
        with get_connection() as connection:
            rows = connection.execute(
                "SELECT event_name, sport_type, gender_category FROM events "
                "WHERE is_active=1 ORDER BY event_name"
            ).fetchall()
        widgets = [self.line(f"{row['event_name']}  •  {row['sport_type'].title()}  •  {row['gender_category'] or 'Open'}")
                   for row in rows]
        self.set_screen("Events", widgets or [self.line("No active events found.")])

    def show_points(self, *_):
        from kivy.uix.spinner import Spinner
        from kivy.uix.checkbox import CheckBox
        from kivy.uix.popup import Popup
        from ipsgm.services.event_points_service import EventPointsService

        with get_connection() as connection:
            events = connection.execute(
                "SELECT id, event_name, sport_type FROM events WHERE is_active=1 ORDER BY event_name"
            ).fetchall()
        event_items = {f"{row['event_name']} ({row['sport_type']})": dict(row) for row in events}
        event_spinner = Spinner(text="Choose event", values=list(event_items), size_hint_y=None, height=dp(50))
        assignment_spinner = Spinner(text="Choose assigned participant", values=(), size_hint_y=None, height=dp(50))
        level_spinner = Spinner(text="Regional", values=("Regional", "State"), size_hint_y=None, height=dp(50))
        place_spinner = Spinner(text="Choose place", values=("1", "2", "3", "4"), size_hint_y=None, height=dp(50))
        tied_row = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(8))
        tied_row.add_widget(Label(text="Fourth place is a tie (athletics only)", halign="left"))
        tied = CheckBox(size_hint=(None, None), size=(dp(42), dp(42)))
        tied_row.add_widget(tied)
        status = self.line("Select an event and participant.", 52)
        assignment_items = {}

        def load_assignments(*_):
            assignment_spinner.values = ()
            assignment_spinner.text = "Choose assigned participant"
            assignment_items.clear()
            selected_event = event_items.get(event_spinner.text)
            if not selected_event:
                return
            with get_connection() as connection:
                rows = connection.execute(
                    "SELECT a.id, s.participant_name, s.pin_number, c.college_code, cl.name AS level_name "
                    "FROM event_assignments a JOIN students s ON s.id=a.student_id "
                    "JOIN colleges c ON c.id=s.college_id "
                    "JOIN competition_levels cl ON cl.id=a.competition_level_id "
                    "WHERE a.event_id=? AND cl.code=? AND a.is_active=1 AND s.is_active=1 "
                    "ORDER BY s.participant_name",
                    (selected_event["id"], level_spinner.text.upper()),
                ).fetchall()
            for row in rows:
                label = f"{row['participant_name']} • {row['pin_number']} • {row['college_code']} • {row['level_name']}"
                assignment_items[label] = dict(row)
            assignment_spinner.values = list(assignment_items)

        event_spinner.bind(text=load_assignments)
        level_spinner.bind(text=load_assignments)

        def save_result(*_):
            selected = assignment_items.get(assignment_spinner.text)
            selected_event = event_items.get(event_spinner.text)
            if not selected or not selected_event:
                status.text = "Choose an event and assigned participant first."
                return
            try:
                with get_connection() as connection:
                    service = EventPointsService(connection)
                    service.record_result(
                        assignment_id=int(selected["id"]),
                        place=int(place_spinner.text),
                        tied=bool(tied.active),
                    )
                status.text = "Result saved. Points are calculated from the official scoring rules."
                self.show_points()
            except (ValueError, TypeError) as exc:
                status.text = str(exc)
            except Exception:
                status.text = "Could not save the result. Check the local application log."

        save_button = Button(text="SAVE POINTS", size_hint_y=None, height=dp(52))
        save_button.bind(on_release=save_result)
        widgets = [
            self.line("Add points for one participant in one event.", 48),
            event_spinner, assignment_spinner, level_spinner, place_spinner, tied_row,
            save_button, status, self.line("Recent results", 44),
        ]
        with get_connection() as connection:
            recent = connection.execute(
                "SELECT s.participant_name, c.college_code, e.event_name, rr.place "
                "FROM event_result_entries rr JOIN event_assignments a ON a.id=rr.assignment_id "
                "JOIN students s ON s.id=a.student_id JOIN colleges c ON c.id=s.college_id "
                "JOIN events e ON e.id=a.event_id ORDER BY rr.recorded_at DESC LIMIT 30"
            ).fetchall()
        widgets.extend([
            self.line(f"{row['participant_name']} • {row['event_name']} • Place {row['place']} • {row['college_code']}")
            for row in recent
        ])
        self.set_screen("Add Points & Results", widgets)

    def on_pause(self):
        return True


if __name__ == "__main__":
    IPSGMMobileApp().run()
