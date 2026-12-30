from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop"))

from kivy.app import App
from kivy.network.urlrequest import UrlRequest
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.spinner import Spinner
from kivy.uix.checkbox import CheckBox
from kivy.uix.popup import Popup

from mobile.theme import track, surface, tile, strip, transition, rgba, BLUE, BASE, MINT, PANEL, MUTED
from ipsgm.app_settings import load_app_settings, save_app_settings
from ipsgm.config import get_database_path
from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.college_service import CollegeService
from ipsgm.services.student_service import StudentService
from ipsgm.services.payment_service import PaymentService
from ipsgm.services.participant_eligibility_service import _date_of_birth
from ipsgm.services.participant_assignment_service import ParticipantAssignmentService
from ipsgm.services.event_points_service import EventPointsService
from ipsgm.services.fee_calculation_service import FeeCalculationService
from ipsgm.services.room_allocation_service import RoomAllocationService
from ipsgm.services.staff_service import StaffService
from ipsgm.services.participant_workbook_parser import ParticipantWorkbookParser
from ipsgm.services.participant_mapping_service import ParticipantMappingService, FIELD_LABELS
from ipsgm.services.participant_data_validator import ParticipantDataValidator
from ipsgm.services.participant_import_service import ParticipantImportService
from mobile.backup import create_backup, restore_backup
from mobile.file_transfer import (
    export_backup_to_document,
    export_text_to_document,
    import_backup_from_document,
    import_workbook_from_document,
)
from mobile.startup_diagnostics import get_diagnostic_log_path


class IPSGMMobileApp(App):
    title = "IPSGM"

    def build(self):
        # The Android app must always use its own private data directory;
        # do not inherit a desktop/dev override from the launching environment.
        os.environ["IPSGM_DATA_DIR"] = self.user_data_dir
        from kivy.utils import platform
        if platform == "android":
            from jnius import autoclass
            activity = autoclass("org.kivy.android.PythonActivity").mActivity
            cache_dir = Path(activity.getCacheDir().getAbsolutePath())
        else:
            cache_dir = Path(self.user_data_dir) / "cache"
        for pattern in ("ipsgm-workbook-*", "ipsgm-import-*"):
            for temporary in cache_dir.glob(pattern):
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        with get_connection() as db:
            run_migrations(db)

        self.settings = load_app_settings()
        self.root_layout = surface(BoxLayout(orientation="vertical", padding=dp(14),
                                             spacing=dp(8)), BASE, 0)
        self.header = self.line("Dashboard", 42, 21)
        self.header.bold = True
        self.meet = tile("", self.show_settings, height=48, size=12)
        self.meet.size_hint_x = None
        self.meet.width = dp(105)
        self.meet.color = rgba(MINT)
        self.root_layout.add_widget(strip(self.header, self.meet))
        self.content = BoxLayout(orientation="vertical")
        self.root_layout.add_widget(self.content)
        self.tabs = [tile(label, fn, height=52, size=13) for label, fn in (
            ("Home", self.show_dashboard), ("Students", self.show_students),
            ("Fees", self.show_fees), ("More", self.show_tools))]
        self.root_layout.add_widget(strip(*self.tabs))
        self.show_dashboard()
        return self.root_layout

    def show_tools(self, *_):
        groups = [
            ("Registration", [("Colleges", self.show_colleges), ("Staff", self.show_staff),
                              ("Import Excel", self.show_import), ("Review imports", self.show_import_review)]),
            ("Meet day", [("Events", self.show_events), ("Assignments", self.show_assignments),
                          ("Chest numbers", self.show_chest), ("Rooms", self.show_rooms),
                          ("Points", self.show_points), ("Standings", self.show_standings)]),
            ("Administration", [("Meet settings", self.show_settings), ("Backup", self.show_backup),
                                ("AI server", self.show_ai_server), ("AI chat", self.show_ai_chat)]),
        ]
        widgets = []
        for name, actions in groups:
            widgets.append(self.line(name, 36, 17))
            for i in range(0, len(actions), 2):
                widgets.append(strip(*(tile(*entry) for entry in actions[i:i+2])))
        widgets.append(tile("Diagnostics", self.show_diagnostics))
        self.set_screen("More", widgets)

    def show_settings(self, *_):
        level = self.picker(("Regional", "State"), self.settings["meet_level"])
        year = self.field("Starting year", self.settings["meet_year"])
        year.input_filter = "int"
        motion = self.picker(("Animations on", "Animations off"),
                             "Animations on" if self.settings["animations"] else "Animations off")
        status = self.line("The selected meet applies across this device.")
        def save(*_):
            try:
                self.settings = save_app_settings(meet_level=level.text, meet_year=int(year.text),
                                                  animations=motion.text == "Animations on")
                self.show_dashboard()
            except (OSError, ValueError) as exc:
                self.report_error(status, exc)
        self.set_screen("Meet settings", [status, self.line("Competition level"), level,
                         self.line("Starting year"), year, motion, self.action("Save settings", save)])

    def current_level(self):
        return self.line(self.settings["meet_level"], 34, 16)

    def _cleanup_import_temp(self):
        state = getattr(self, "_import_state", None)
        if not isinstance(state, dict):
            return
        temporary = state.pop("temporary_path", None)
        if temporary:
            try:
                Path(temporary).unlink(missing_ok=True)
            except OSError:
                pass
        state["path"] = None

    def set_screen(self, title, widgets):
        if title != "Excel participant import":
            self._cleanup_import_temp()
        self.header.text = title
        self.meet.text = self.settings["meet_level"]
        current = {"Dashboard": 0, "Students": 1, "Edit student": 1, "Add student": 1,
                   "College fees": 2, "Collect fees": 2, "Bulk approval": 1}.get(title, 3)
        for i, tab in enumerate(self.tabs):
            tab.paint.rgba = rgba(BLUE if i == current else PANEL)
        self.content.clear_widgets()
        scroll = ScrollView(do_scroll_x=False, bar_width=dp(3))
        body = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None,
                         padding=(0, dp(5)))
        body.bind(minimum_height=body.setter("height"))
        for widget in widgets:
            body.add_widget(widget)
        scroll.add_widget(body)
        self.content.add_widget(scroll)
        transition(scroll, self.settings["animations"])

    @staticmethod
    def line(text, height=42, size=14):
        label = Label(
            text=str(text),
            color=rgba(MUTED) if size < 16 else (1, 1, 1, 1),
            size_hint_y=None,
            height=dp(height),
            font_size=f"{size}sp",
            halign="left",
            valign="middle",
        )
        label.bind(size=lambda widget, size: setattr(widget, "text_size", (size[0], None)))
        label.bind(
            texture_size=lambda widget, size: setattr(
                widget, "height", max(dp(height), size[1] + dp(8))
            )
        )
        return label

    @staticmethod
    def field(hint, text="", multiline=False):
        return TextInput(background_normal="", background_active="", background_color=rgba(PANEL),
                         foreground_color=(1,1,1,1), hint_text_color=rgba(MUTED), cursor_color=rgba(MINT),
                         hint_text=hint, text=str(text or ""), multiline=multiline,
                         size_hint_y=None, height=dp(48 if not multiline else 90),
                         padding=(dp(12), dp(12)), font_size="15sp")

    @staticmethod
    def picker(values, prompt):
        values = tuple(str(v) for v in values)
        return Spinner(background_normal="", background_down="", background_color=rgba(PANEL),
                       shorten=True, shorten_from="right", text=prompt, values=values, size_hint_y=None, height=dp(48),
                       font_size="14sp")

    @staticmethod
    def action(text, callback):
        return tile(text, callback, BLUE)

    @staticmethod
    def rows(sql, params=()):
        with get_connection() as db:
            return [dict(row) for row in db.execute(sql, params).fetchall()]

    def report_error(self, status, exc):
        status.text = str(exc)[:240]


    def show_diagnostics(self, *_):
        """Show startup log details and export them without ADB or root access."""
        import logging

        path = get_diagnostic_log_path() or (Path(self.user_data_dir) / "logs" / "startup.log")
        status = self.line("Choose Export Log and save the file in Downloads.", 58)
        preview = TextInput(
            text="",
            readonly=True,
            multiline=True,
            size_hint_y=None,
            height=dp(300),
            font_size="11sp",
        )

        def refresh_preview():
            try:
                if path.is_file():
                    preview.text = path.read_text(encoding="utf-8", errors="replace")[-16000:]
                    status.text = f"Log found • {path.stat().st_size} bytes"
                else:
                    preview.text = "No startup log has been created yet."
                    status.text = "No log file found. This build may not have reached Python startup."
            except OSError as exc:
                preview.text = f"Could not read diagnostic log: {exc}"
                status.text = "Could not read the log."

        def export_log(*_):
            try:
                for handler in logging.getLogger().handlers:
                    try:
                        handler.flush()
                    except Exception:
                        pass
                if not path.is_file():
                    raise FileNotFoundError("No diagnostic log exists on this installation.")
                status.text = "Choose Downloads in the Android save dialog, then tap Save."
                def completed(saved_uri, error):
                    if error:
                        status.text = f"Export failed: {error}"
                    else:
                        status.text = "Diagnostic log exported successfully. Find IPSGM-startup-log.txt in Downloads."
                export_text_to_document(path, completed)
            except Exception as exc:
                status.text = f"Could not export log: {exc}"

        refresh_preview()
        widgets = [
            self.line("Startup diagnostics", 48, 18),
            self.line("This page reads the app-private startup log and exports a copy through Android's Save As screen. No ADB or root is needed.", 86),
            self.action("REFRESH LOG", lambda *_: refresh_preview()),
            self.action("EXPORT LOG TO DOWNLOADS", export_log),
            preview,
            status,
        ]
        self.set_screen("Diagnostics", widgets)

    def show_dashboard(self, *_):
        stats = self.rows("""SELECT
            (SELECT count(*) FROM colleges WHERE is_active=1) AS colleges,
            (SELECT count(*) FROM students WHERE is_active=1) AS students,
            (SELECT count(*) FROM staff_members WHERE is_active=1) AS staff,
            (SELECT count(*) FROM students WHERE is_active=1 AND chest_number IS NOT NULL) AS numbers,
            (SELECT count(*) FROM students WHERE is_active=1 AND approval_status='PENDING') AS pending""")[0]
        year = self.settings["meet_year"]
        hero = surface(BoxLayout(orientation="vertical", size_hint_y=None,
                                 padding=(dp(16), dp(10))), BLUE, 20)
        track(hero)
        hero.bind(minimum_height=hero.setter("height"))
        hero.add_widget(self.line(f"IPSGM   /   {year}–{year+1}", 36, 19))
        hero.add_widget(self.line(f"{stats['pending']} students awaiting approval", 30, 14))

        def metric(key, label, callback):
            card = tile(f"[size=24sp][color=62e2ca]{stats[key]:,}[/color][/size]\n{label}",
                        callback, height=86, size=14)
            card.markup = True
            return card

        self.set_screen("Dashboard", [hero,
            strip(metric("colleges", "Colleges", self.show_colleges),
                  metric("students", "Students", self.show_students)),
            strip(metric("staff", "Staff", self.show_staff),
                  metric("numbers", "Chest numbers", self.show_chest)),
            self.line("Quick actions", 38, 17),
            strip(tile("Review pending", lambda *_: self.show_students(state="Pending")),
                  tile("Import Excel", self.show_import)),
            strip(tile("Enter points", self.show_points), tile("Standings", self.show_standings)),
            self.line("Offline   •   Saved on this device", 32, 13)])

    def show_import(self, *_):
        colleges=self.rows("SELECT id,college_code,name FROM colleges WHERE is_active=1 ORDER BY name")
        college_map={f"{r['college_code']} • {r['name']}":r['id'] for r in colleges}
        college=self.picker(college_map,"Choose the college that submitted this workbook")
        selected_path=self.line("No workbook selected. Choose an .xlsx or .xlsm file.",58)
        status=self.line("Import is a review-first process. Nothing is saved until you confirm.",58)
        preview=BoxLayout(orientation="vertical",size_hint_y=None,spacing=dp(4))
        preview.bind(minimum_height=preview.setter("height"))
        self._import_state={"path":None,"inspection":None,"sheet":None,"mapping":{},"validation":None}
        def choose_file(*_):
            # Do not allow a failed/new picker attempt to leave an older
            # workbook validation eligible for accidental import.
            self._import_state.update({
                "path":None,"temporary_path":None,"inspection":None,
                "sheet":None,"mapping":{},"validation":None,"records":[],
            })
            selected_path.text="No workbook selected. Choose an .xlsx or .xlsm file."
            preview.clear_widgets()
            status.text="Choose an .xlsx or .xlsm workbook..."
            def selected(path,error):
                if error:
                    status.text=error
                    return
                try:
                    inspection=ParticipantWorkbookParser().inspect(path)
                    candidates=[s for s in inspection["sheets"] if s.get("source_rows") is not None and s.get("columns")]
                    if not candidates:
                        raise ValueError("No participant table was detected in this workbook.")
                    previous=self._import_state.get("temporary_path")
                    if previous:
                        Path(previous).unlink(missing_ok=True)
                    self._import_state.update({"path":path,"temporary_path":path,"inspection":inspection,
                                               "sheet":None,"mapping":{},"validation":None})
                    selected_path.text=f"Selected: {inspection['file_name']} • {len(candidates)} candidate sheet(s)"
                    status.text="Workbook inspected. Select a sheet and review its column mapping."
                    sheet.values=tuple(s["sheet"] for s in candidates)
                    sheet.text=sheet.values[0]
                    load_sheet()
                except Exception as exc:
                    Path(path).unlink(missing_ok=True)
                    self.report_error(status,exc)
            try:
                import_workbook_from_document(selected)
            except Exception as exc:
                self.report_error(status,exc)
        sheet=self.picker((),"Choose worksheet")
        mapping_box=BoxLayout(orientation="vertical",size_hint_y=None,spacing=dp(5))
        mapping_box.bind(minimum_height=mapping_box.setter("height"))
        mapping_controls=[]
        def load_sheet(*_):
            inspection=self._import_state.get("inspection")
            if not inspection or sheet.text not in sheet.values:return
            data=next(s for s in inspection["sheets"] if s["sheet"]==sheet.text)
            self._import_state["sheet"]=data
            mapping_box.clear_widgets()
            mapping_controls.clear()
            suggestions=ParticipantMappingService.suggested_index_mapping(data["source_columns"],data["mappings"])
            targets=[""]+[f for f in FIELD_LABELS if f not in {"date_of_birth", "year_or_branch", "mobile"}]
            mapping_box.add_widget(self.line(f"Worksheet: {data['sheet']} • Header row: {data['header_row']} • {len(data['source_rows'])} data rows",52))
            for column in data["source_columns"]:
                index=column["index"]
                label=column["header"] or f"Column {index+1}"
                control=self.picker(targets,"Ignore this column")
                suggested=suggestions.get(index,"")
                control.text=suggested if suggested in targets else ""
                mapping_controls.append((index,control))
                mapping_box.add_widget(self.line(f"Column: {label}",32))
                mapping_box.add_widget(control)
            self._import_state["mapping_controls"]=mapping_controls
            status.text="Check every mapping. PIN Number and Participant Name are required."
        sheet.bind(text=load_sheet)
        def validate(*_):
            try:
                if college.text not in college_map:raise ValueError("Choose the submitting college.")
                data=self._import_state.get("sheet")
                if not data:raise ValueError("Choose a workbook and worksheet first.")
                mapping={index:control.text for index,control in self._import_state["mapping_controls"]}
                records=ParticipantMappingService().map_rows(data["source_rows"],mapping)
                result=ParticipantDataValidator().validate(records)
                self._import_state.update({"mapping":mapping,"validation":result,"records":records})
                preview.clear_widgets()
                summary=result["summary"]
                preview.add_widget(self.line(
                    f"Rows: {summary['total']} • Valid: {summary['valid']} • Invalid: {summary['invalid']} • Warnings: {summary['warnings']}",56,16))
                for index,item in enumerate(result["records"][:30],start=1):
                    record=item["record"]
                    message=f"{index}. {record.get('participant_name','(no name)')} • {record.get('pin_number','(no PIN)')} • {item['status']}"
                    if item["errors"]:message+=" • "+"; ".join(item["errors"])
                    elif item["warnings"]:message+=" • "+"; ".join(item["warnings"])
                    preview.add_widget(self.line(message,58))
                status.text="Review complete. Invalid rows will be skipped; valid rows can be imported."
            except Exception as exc:self.report_error(status,exc)
        def import_valid(*_):
            try:
                if college.text not in college_map:raise ValueError("Choose the submitting college.")
                result=self._import_state.get("validation")
                data=self._import_state.get("sheet")
                if not result or not data:raise ValueError("Validate the workbook before importing.")
                # Rebuild the preview from current mapping controls at import
                # time; operators may edit mappings after the last validation.
                mapping={index:control.text for index,control in self._import_state["mapping_controls"]}
                records=ParticipantMappingService().map_rows(data["source_rows"],mapping)
                result=ParticipantDataValidator().validate(records)
                self._import_state.update({"mapping":mapping,"validation":result,"records":records})
                valid=[item["record"] for item in result["records"] if not item["errors"]]
                invalid=result["summary"]["invalid"]
                if not valid:raise ValueError("No valid participant rows are available to import.")
                with get_connection() as db:
                    outcome=ParticipantImportService(db).import_records(
                        college_id=college_map[college.text],
                        source_file=self._import_state["inspection"]["file_name"],
                        source_sheet=data["sheet"],records=valid,invalid_count=invalid)
                status.text=(f"Import {outcome['status']}: inserted {outcome['inserted']}, "
                             f"duplicates {len(outcome['duplicates'])}, invalid {outcome['invalid']}. "
                             f"Event choices matched {outcome['event_preferences']['matched']}, "
                             f"unmatched {outcome['event_preferences']['unmatched']}.")
                preview.clear_widgets()
                preview.add_widget(self.line(status.text,80))
                preview.add_widget(self.line("Imported event choices are retained for later review.",52))
                temporary=self._import_state.get("temporary_path")
                if temporary:
                    Path(temporary).unlink(missing_ok=True)
                    self._import_state["temporary_path"]=None
            except Exception as exc:self.report_error(status,exc)
        widgets=[self.line("Import participants from college Excel workbook",46,17),college,
                 self.action("SELECT EXCEL WORKBOOK",choose_file),selected_path,sheet,
                 mapping_box,self.action("VALIDATE & PREVIEW",validate),preview,
                 self.action("IMPORT VALID ROWS",import_valid),status]
        self.set_screen("Excel participant import",widgets)

    def show_import_review(self, *_):
        colleges=self.rows("SELECT id,college_code,name FROM colleges WHERE is_active=1 ORDER BY name")
        college_map={f"{r['college_code']} • {r['name']}":r['id'] for r in colleges}
        college=self.picker(["All colleges"]+list(college_map),"Filter import history by college")
        batches_box=BoxLayout(orientation="vertical",size_hint_y=None,spacing=dp(4))
        batches_box.bind(minimum_height=batches_box.setter("height"))
        def refresh_batches(*_):
            batches_box.clear_widgets()
            with get_connection() as db:
                service=ParticipantImportService(db)
                rows=service.list_batches(college_map.get(college.text) if college.text!="All colleges" else None)
            if not rows:batches_box.add_widget(self.line("No import batches recorded.",48))
            for row in rows:
                batches_box.add_widget(self.line(
                    f"{row['source_file']} • {row['source_sheet']} • {row['status']} • "
                    f"total {row['total_rows']} / inserted {row['inserted_rows']} / "
                    f"duplicates {row['duplicate_rows']} / invalid {row['invalid_rows']}",64))
        college.bind(text=refresh_batches)
        refresh_batches()

        with get_connection() as db:
            pending=[dict(r) for r in ParticipantImportService(db).list_event_preferences(match_status="UNMATCHED")]
        preference_map={
            f"{r['participant_name']} • {r['pin_number']} • {r['source_event_name']}":r
            for r in pending
        }
        preference=self.picker(preference_map,"Choose unmatched imported event choice")
        events=self.rows("SELECT id,event_code,event_name,gender_category FROM events WHERE is_active=1 AND gender_category IN ('Male','Mixed','Open') ORDER BY event_name")
        event_map={f"{r['event_code']} • {r['event_name']}":r['id'] for r in events}
        event=self.picker(event_map,"Link to official event")
        status=self.line(f"{len(pending)} unmatched event choice(s) need review.",58)
        def resolve(*_):
            try:
                row=preference_map.get(preference.text)
                if not row or event.text not in event_map:
                    raise ValueError("Choose an imported choice and an official event.")
                with get_connection() as db:
                    ParticipantImportService(db).resolve_event_preference(row["id"],event_map[event.text])
                status.text="Event choice linked to official event."
                self.show_import_review()
            except Exception as exc:self.report_error(status,exc)
        widgets=[self.line("Import history",44,17),college,batches_box,
                 self.line("Unmatched event choices",44,17),preference,event,
                 self.action("LINK SELECTED EVENT CHOICE",resolve),status]
        self.set_screen("Import review",widgets)

    def show_colleges(self, *_):
        search = self.field("Search college code, name or district")
        form = [self.line("Add college", 40, 17)]
        code, name = self.field("College code"), self.field("College name")
        district, strength = self.field("District"), self.field("Total student strength (number)")
        form += [code, name, district, strength]
        status = self.line("College records", 46)
        def create(*_):
            try:
                with get_connection() as db:
                    CollegeService().create_college({
                        "college_code": code.text, "name": name.text, "district": district.text,
                        "student_strength": strength.text or None,
                    })
                status.text = "College saved."
                self.show_colleges()
            except Exception as exc:
                self.report_error(status, exc)
        form.append(self.action("ADD COLLEGE", create))

        active_colleges=CollegeService().list_colleges(include_inactive=False)
        edit_map={f"{r['college_code']} • {r['name']}":r['id'] for r in active_colleges}
        selected=self.picker(edit_map,"Select college to edit or deactivate")
        edit_code=self.field("College code")
        edit_name=self.field("College name")
        edit_district=self.field("District")
        edit_strength=self.field("Total student strength")
        edit_address=self.field("Address")
        edit_contact=self.field("Contact person")
        edit_email=self.field("Contact email")
        edit_status=self.line("Edit or deactivate an existing college.",44)
        def load_college(*_):
            row=CollegeService().get_college(edit_map[selected.text]) if selected.text in edit_map else None
            if not row: return
            for control,value in ((edit_code,row.get("college_code")),(edit_name,row.get("name")),
                (edit_district,row.get("district")),(edit_strength,row.get("student_strength")),
                (edit_address,row.get("address")),(edit_contact,row.get("contact_person")),
                (edit_email,row.get("contact_email"))):
                control.text=str(value or "")
        selected.bind(text=load_college)
        def save_college(*_):
            try:
                if selected.text not in edit_map: raise ValueError("Select a college to edit.")
                CollegeService().update_college(edit_map[selected.text],{
                    "college_code":edit_code.text,"name":edit_name.text,"district":edit_district.text,
                    "student_strength":edit_strength.text or None,"address":edit_address.text,
                    "contact_person":edit_contact.text,
                    "contact_email":edit_email.text,
                })
                edit_status.text="College updated."
                self.show_colleges()
            except Exception as exc: self.report_error(edit_status,exc)
        def deactivate_college(*_):
            try:
                if selected.text not in edit_map: raise ValueError("Select a college to deactivate.")
                CollegeService().deactivate_college(edit_map[selected.text])
                edit_status.text="College deactivated."
                self.show_colleges()
            except Exception as exc: self.report_error(edit_status,exc)
        form += [self.line("Edit / deactivate college",42,17),selected,edit_code,edit_name,
                 edit_district,edit_strength,edit_address,edit_contact,edit_email,
                 self.action("SAVE COLLEGE CHANGES",save_college),
                 self.action("DEACTIVATE COLLEGE",deactivate_college),edit_status]
        result_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(4))
        result_box.bind(minimum_height=result_box.setter("height"))
        def refresh(*_):
            result_box.clear_widgets()
            with get_connection() as db:
                rows = CollegeService().list_colleges(search.text)
            for row in rows:
                result_box.add_widget(self.line(
                    f"{row['college_code']} • {row['name']} • {row.get('district') or 'District not set'}", 52
                ))
        search.bind(text=refresh)
        refresh()
        form += [status, search, result_box]
        self.set_screen("Colleges", form)

    def batch_controls(self, college, done, *, college_id=None, balances=None):
        """Share selection across rendered pages while limiting actions to filtered IDs."""
        from kivy.clock import Clock
        paying = balances is not None
        level = self.settings["meet_level"]
        selected = set()
        matches = []
        summary = self.line("", 38)
        checks = {}
        action = "Collect" if paying else "Approve"

        def update():
            count = len(selected)
            total = sum(balances[i] for i in selected) if paying else 0
            summary.text = f"{count} of {len(matches)} {'unpaid' if paying else 'pending'} selected" + (f"   ·   ₹{total/100:,.2f}" if paying else "")
            submit.text = f"{action} ({count})"
            submit.disabled = not count
            select.text = "Clear selection" if count and count == len(matches) else "Select all"
            select.disabled = not matches

        def toggle(_, active, sid):
            if active:
                selected.add(sid)
            else:
                selected.discard(sid)
            update()

        def select_all(*_):
            if len(selected) == len(matches):
                selected.clear()
            else:
                selected.update(r["id"] for r in matches)
            for sid, check in checks.items():
                check.active = sid in selected
            update()

        def reset(rows):
            selected.clear()
            checks.clear()
            matches[:] = rows
            update()

        def with_checkbox(sid, button):
            check = CheckBox(size_hint=(None, None), size=(dp(48), dp(56)), active=sid in selected)
            check.bind(active=lambda w, value: toggle(w, value, sid))
            checks[sid] = check
            return strip(check, button)

        def confirm_batch(*_):
            targets = [r for r in matches if r["id"] in selected]
            if not targets:
                return
            amount = sum(balances[r["id"]] for r in targets) if paying else 0
            prompt = (f"Record ₹{amount/100:,.2f} cash for {len(targets)} students" if paying else
                      f"Approve {len(targets)} pending students after eligibility checks")
            prompt += f" at {college.text} ({level})? Includes selected rows beyond this page."
            self.confirm(prompt, lambda: process(targets))

        def process(targets):
            progress = self.line("Checking students…")
            popup = Popup(title=action, content=progress, auto_dismiss=False, size_hint=(.9, None), height=dp(165))
            popup.open()
            failures = []
            processed = collected = 0

            def step(_dt):
                nonlocal processed, collected
                # Yield between small groups so the phone can repaint progress.
                for row in targets[processed:processed+5]:
                    sid = row["id"]
                    try:
                        with get_connection() as db:
                            if paying:
                                PaymentService(db).record_payment(
                                    college_id=college_id, charge_code=f"STUDENT_{level.upper()}",
                                    amount=balances[sid]/100, level_code=level.upper(),
                                    notes=f"PERSON_PAYMENT|STUDENT|{sid}|{level.upper()}")
                            else:
                                if not db.execute("SELECT 1 FROM students WHERE id=? AND approval_status='PENDING'",
                                                  (sid,)).fetchone():
                                    raise ValueError("Approval status changed.")
                                StudentService(db).approve_student(sid, level)
                        if paying:
                            collected += balances[sid]
                    except Exception as exc:
                        failures.append(f"{row['college_code']} · {row['pin_number']} — {exc}")
                    processed += 1
                progress.text = f"{processed} of {len(targets)} checked"
                if processed < len(targets):
                    Clock.schedule_once(step, 0)
                    return
                popup.dismiss()
                success = processed - len(failures)
                result = (f"Collected ₹{collected/100:,.2f} from {success} students" if paying else
                          f"Approved {success} students") + f" · {len(failures)} skipped"
                self.set_screen("Batch results", [self.line(result, 60, 17),
                    tile("Back to fees" if paying else "Back to students", lambda *_: done(), BLUE),
                    *[self.line(reason) for reason in failures]])
            Clock.schedule_once(step, 0)

        select = tile("Select all", select_all)
        submit = tile(action, confirm_batch, BLUE)
        return [summary, strip(select, submit)], reset, with_checkbox

    def show_students(self, *_, state="All statuses", query="", message="", selected_college=None):
        search = self.field("Search name, PIN or college code", query)
        status = self.picker(("All statuses", "Pending", "Approved", "Rejected"), state)
        choices = {f"{r['college_code']} · {r['name']}": r["id"] for r in self.rows(
            "SELECT id, college_code, name FROM colleges WHERE is_active=1 ORDER BY college_code")}
        college = self.picker(["All colleges", *choices],
                              next((k for k, v in choices.items() if v == selected_college), "All colleges"))
        results = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8))
        results.bind(minimum_height=results.setter("height"))
        count = self.line("", 36)

        def filters():
            return dict(state=status.text, query=search.text, selected_college=choices.get(college.text))

        controls, reset, with_checkbox = self.batch_controls(college, lambda: self.show_students(**filters()))
        rows = []
        def refresh(*_, start=0):
            if start == 0:
                results.clear_widgets()
                term = search.text.strip().casefold()
                cid = choices.get(college.text)
                rows[:] = [r for r in self.rows("""SELECT s.id, s.pin_number, s.participant_name,
                    s.approval_status, c.college_code FROM students s JOIN colleges c ON c.id=s.college_id
                    WHERE s.is_active=1 AND c.is_active=1 AND (? IS NULL OR s.college_id=?)
                    AND (?='All statuses' OR s.approval_status=upper(?))
                    ORDER BY s.participant_name COLLATE NOCASE, s.id""", (cid,cid,status.text,status.text))
                    if term in f"{r['participant_name']} {r['pin_number']} {r['college_code']}".casefold()]
                reset(r for r in rows if r["approval_status"] == "PENDING")
            else:
                results.remove_widget(more)
            for row in rows[start:start+25]:
                def edit(_, sid=row["id"]):
                    record, = self.rows("""SELECT s.*, c.college_code, c.name AS college_name
                        FROM students s JOIN colleges c ON c.id=s.college_id WHERE s.id=?""", (sid,))
                    self.student_form(record, **filters())
                button = tile(f"{row['participant_name']}   ·   {row['approval_status'].title()}\n"
                              f"{row['pin_number']}   /   {row['college_code']}", edit, height=64, size=14)
                results.add_widget(with_checkbox(row["id"], button) if row["approval_status"] == "PENDING" else button)
            count.text = f"{len(rows)} students   ·   Tap a name to edit" if rows else "No matching students"
            if len(rows) > start+25:
                results.add_widget(more)
        more = tile("Show more", lambda *_: refresh(start=len(results.children)-1), BLUE)
        for field in (search, status, college):
            field.bind(text=refresh)
        refresh()
        add = tile("Add student", lambda *_: self.student_form(**filters()), BLUE)
        self.set_screen("Students", ([self.line(message)] if message else []) +
                        [college, search, strip(status, add), *controls, count, results])

    def student_form(self, record=None, *, state="All statuses", query="", selected_college=None):
        row = record or {}
        colleges = self.rows("SELECT id, college_code, name FROM colleges WHERE is_active=1 ORDER BY name")
        choices = {f"{r['college_code']} · {r['name']}": r["id"] for r in colleges}
        college = self.line(f"{row['college_code']} · {row['college_name']}") if row else self.picker(choices, next((k for k, v in choices.items() if v == selected_college), "Choose college"))
        fields = {key: self.field(label, row.get(key)) for key, label in (
            ("pin_number", "PIN number"), ("participant_name", "Participant full name"),
            ("mobile", "Mobile number"), ("date_of_birth", "Date of birth (DD-MM-YYYY)"),
            ("branch_department", "Branch / Department"), ("year_of_study", "Year of study"))}
        fields["mobile"].input_type = "tel"
        events = self.rows("""SELECT id,event_name FROM events WHERE is_active=1
            AND gender_category IN (?, 'Mixed', 'Open') ORDER BY event_name""", (row.get("gender") or "Male",))
        options = {r["event_name"]:r["id"] for r in events}
        event = self.picker(options, "Add event preference (optional)")
        event.disabled = row.get("approval_status") == "APPROVED"
        if event.disabled:
            event.text = "Use Assignments for approved students"
        status = self.line("Save changes before reviewing approval." if row else "College, PIN and name are required.")
        def back(message=""):
            self.show_students(state=state, query=query, message=message, selected_college=selected_college)

        def save(*_):
            try:
                data = {key: widget.text.strip() for key, widget in fields.items()}
                if data["date_of_birth"] and not _date_of_birth(data["date_of_birth"]):
                    raise ValueError("Enter a valid date of birth as DD-MM-YYYY.")
                with get_connection() as db:
                    service = StudentService(db)
                    if row:
                        sid = row["id"]
                        service.update_student(sid, data)
                    else:
                        if college.text not in choices:
                            raise ValueError("Choose a college.")
                        sid = service.create_student(dict(data, college_id=choices[college.text], gender="Male"))
                    if not event.disabled and event.text in options:
                        db.execute("""INSERT INTO participant_event_preferences
                            (student_id, import_batch_id, source_event_name, event_id, match_status)
                            SELECT ?, ?, ?, ?, 'MATCHED' WHERE NOT EXISTS (
                            SELECT 1 FROM participant_event_preferences WHERE student_id=? AND event_id=?)""",
                            (sid, row.get("source_import_batch"), event.text, options[event.text], sid, options[event.text]))
                back("Student saved.")
            except Exception as exc:
                self.report_error(status, exc)

        widgets = [college]
        for field in fields.values():
            if row:
                widgets.append(self.line(field.hint_text, 24, 13))
            widgets.append(field)
        if row:
            preferences = self.rows("""SELECT e.event_name FROM events e JOIN participant_event_preferences p
                ON p.event_id=e.id WHERE p.student_id=? UNION SELECT e.event_name FROM events e
                JOIN event_assignments a ON a.event_id=e.id JOIN competition_levels l ON l.id=a.competition_level_id
                WHERE a.student_id=? AND a.is_active=1 AND l.code=?""",
                (row["id"], row["id"], self.settings["meet_level"].upper()))
            widgets.append(self.line(", ".join(r["event_name"] for r in preferences) or "No events selected"))
        widgets += [event, strip(tile("Cancel", lambda *_: back()), tile("Save student", save, BLUE)), status]
        if row:
            def review(action):
                def apply():
                    try:
                        with get_connection() as db:
                            service = StudentService(db)
                            if action == "Approve":
                                service.approve_student(row["id"], self.settings["meet_level"])
                            elif action == "Reject":
                                service.reject_student(row["id"])
                            else:
                                service.students.deactivate(row["id"])
                        back("Student status updated.")
                    except Exception as exc:
                        self.report_error(status, exc)
                self.confirm(f"{action} {row['participant_name']} ({row['pin_number']}) using saved details?", apply)
            widgets += [strip(tile("Approve", lambda *_: review("Approve")),
                              tile("Reject", lambda *_: review("Reject"))),
                        tile("Deactivate student", lambda *_: review("Deactivate"), "#823042")]
        self.set_screen("Edit student" if row else "Add student", widgets)

    def confirm(self, text, callback):
        content = BoxLayout(orientation="vertical", spacing=dp(10))
        message = ScrollView(do_scroll_x=False)
        message.add_widget(self.line(text, 66))
        content.add_widget(message)
        popup = Popup(title="Confirm", content=content, size_hint=(.92, None), height=dp(245))
        def accept(*_):
            popup.dismiss()
            callback()
        content.add_widget(strip(tile("Cancel", popup.dismiss), tile("Confirm", accept, BLUE)))
        popup.open()

    def show_chest(self, *_, message=""):
        from ipsgm.services.chest_roster import athletics_roster
        level = self.settings["meet_level"]
        with get_connection() as db:
            rows = athletics_roster(db, level)
        ready = [r["id"] for r in rows if r["approval_status"] == "APPROVED"
                 and r["fully_paid"] and r["chest_number"] is None]
        status = self.line(message or "Only approved, fully paid athletes can receive a number.")
        def allocate():
            try:
                with get_connection() as db:
                    issued = ParticipantAssignmentService(db).allocate_chest_numbers(ready, level=level)
                self.show_chest(message=f"Confirmed {len(issued)} chest numbers.")
            except Exception as exc:
                self.report_error(status, exc)
        button = tile(f"Allocate all ready ({len(ready)})", lambda *_: self.confirm(
            f"Assign numbers to all {len(ready)} ready athletes across {level} colleges?", allocate), BLUE)
        button.disabled = not ready
        search = self.field("Find by name, PIN, college or number")
        results = BoxLayout(orientation="vertical", size_hint_y=None)
        results.bind(minimum_height=results.setter("height"))
        def refresh(*_, start=0):
            results.clear_widgets()
            matches = []
            for r in rows:
                state = (f"#{r['chest_number']}" if r["chest_number"] is not None else
                         r["approval_status"].title() if r["approval_status"] != "APPROVED" else
                         "Ready" if r["fully_paid"] else "Payment due")
                text = f"{r['participant_name']}   ·   {state}\n{r['pin_number']}   /   {r['college_code']}   ·   {r['events']}"
                if search.text.strip().casefold() in text.casefold():
                    matches.append(text)
            results.add_widget(self.line(f"{len(matches)} athletes", 32))
            for text in matches[start:start+20]:
                results.add_widget(self.line(text, 62))
            if start:
                results.add_widget(tile("Previous", lambda *_: refresh(start=start-20)))
            if len(matches) > start+20:
                results.add_widget(tile("Next", lambda *_: refresh(start=start+20)))
        search.bind(text=refresh)
        refresh()
        self.set_screen("Chest numbers", [status, button, search, results])

    def show_events(self, *_):
        rows = self.rows("SELECT event_name, sport_type, event_type, gender_category FROM events WHERE is_active=1 AND gender_category IN ('Male','Mixed','Open') ORDER BY event_name")
        self.set_screen("Event catalogue", [self.line(
            f"{r['event_name']} • {r['sport_type'].title()} • {r['event_type'] or 'Game'}", 52
        ) for r in rows] or [self.line("No events configured.")])

    def show_assignments(self, *_):
        students = self.rows("SELECT s.id,s.pin_number,s.participant_name,c.college_code FROM students s JOIN colleges c ON c.id=s.college_id WHERE s.is_active=1 ORDER BY s.participant_name")
        events = self.rows("SELECT id,event_name,sport_type FROM events WHERE is_active=1 AND gender_category IN ('Male','Mixed','Open') ORDER BY event_name")
        smap = {f"{r['participant_name']} • {r['pin_number']} • {r['college_code']}":r['id'] for r in students}
        emap = {f"{r['event_name']} ({r['sport_type']})":r['id'] for r in events}
        student, event = self.picker(smap, "Choose participant"), self.picker(emap, "Choose event")
        level = self.current_level()
        status = self.line("Assign a participant to an event.", 54)
        def assign(*_):
            try:
                if student.text not in smap or event.text not in emap or level.text not in ("Regional","State"):
                    raise ValueError("Choose a participant and an event.")
                with get_connection() as db:
                    result = ParticipantAssignmentService(db).assign(
                        student_id=smap[student.text], event_id=emap[event.text],
                        competition_level=level.text,
                    )
                status.text = f"Assigned. Chest number: {result.get('chest_number','generated')}"
                self.show_assignments()
            except Exception as exc:
                self.report_error(status, exc)
        widgets = [self.line("Assign participant to event", 42, 17), student, event, level,
                   self.action("ASSIGN TO EVENT", assign), status, self.line("Current assignments", 42, 17)]
        assignments = self.rows(
            "SELECT s.participant_name,e.event_name,s.chest_number,cl.name AS level FROM event_assignments a "
            "JOIN students s ON s.id=a.student_id JOIN events e ON e.id=a.event_id "
            "JOIN competition_levels cl ON cl.id=a.competition_level_id WHERE a.is_active=1 AND cl.code=? "
            "ORDER BY a.assigned_at DESC LIMIT 100", (level.text.upper(),)
        )
        widgets.extend(self.line(f"{r['participant_name']} • {r['event_name']} • {r['level']} • {r['chest_number'] or ''}", 54) for r in assignments)
        self.set_screen("Event assignments", widgets)

    def show_points(self, *_):
        with get_connection() as db:
            EventPointsService(db).sync_approved_event_preferences(competition_level=self.settings["meet_level"])
        events = self.rows("SELECT id,event_name,sport_type FROM events WHERE is_active=1 AND gender_category IN ('Male','Mixed','Open') ORDER BY event_name")
        emap = {f"{r['event_name']} ({r['sport_type']})":r for r in events}
        event = self.picker(emap, "Choose event")
        level = self.current_level()
        participant = self.picker((), "Choose assigned participant")
        place = self.picker(("1","2","3","4"), "Place")
        tied_row = BoxLayout(size_hint_y=None, height=dp(42))
        tied_row.add_widget(Label(text="Fourth-place tie (athletics only)", halign="left"))
        tied = CheckBox(size_hint=(None,None), size=(dp(42),dp(42)))
        tied_row.add_widget(tied)
        status = self.line("Choose an event and a participant.", 52)
        amap = {}
        def load(*_):
            participant.text = "Choose assigned participant"
            amap.clear()
            if event.text not in emap or level.text not in ("Regional","State"):
                participant.values = ()
                return
            rows = self.rows(
                "SELECT a.id,s.participant_name,s.pin_number,c.college_code FROM event_assignments a "
                "JOIN students s ON s.id=a.student_id JOIN colleges c ON c.id=s.college_id "
                "JOIN competition_levels cl ON cl.id=a.competition_level_id "
                "WHERE a.event_id=? AND cl.code=? AND a.is_active=1 AND s.is_active=1 AND s.approval_status='APPROVED' ORDER BY s.participant_name",
                (emap[event.text]["id"],level.text.upper())
            )
            for r in rows:
                amap[f"{r['participant_name']} • {r['pin_number']} • {r['college_code']}"]=r['id']
            participant.values=tuple(amap)
        event.bind(text=load); level.bind(text=load)
        def save(*_):
            try:
                if participant.text not in amap or place.text not in ("1","2","3","4"):
                    raise ValueError("Choose participant and placing.")
                with get_connection() as db:
                    EventPointsService(db).record_result(
                        assignment_id=amap[participant.text], place=int(place.text), tied=bool(tied.active)
                    )
                status.text="Result saved. Points calculated from official rules."
                self.show_points()
            except Exception as exc:
                self.report_error(status,exc)
        widgets=[self.line("Points are awarded per participant, per event.",48,16),event,level,participant,place,
                 tied_row,self.action("SAVE POINTS",save),status,self.line("Recent student awards",44,16)]
        recent=self.rows(
            "SELECT s.participant_name,c.college_code,e.event_name,rr.place,rr.tied,e.sport_type "
            "FROM event_result_entries rr JOIN event_assignments a ON a.id=rr.assignment_id "
            "JOIN students s ON s.id=a.student_id JOIN colleges c ON c.id=s.college_id "
            "JOIN events e ON e.id=a.event_id ORDER BY rr.recorded_at DESC LIMIT 40"
        )
        widgets.extend(self.line(f"{r['participant_name']} • {r['event_name']} • Place {r['place']} • {r['college_code']}",52) for r in recent)
        self.set_screen("Add Points & Results",widgets)

    def show_standings(self, *_):
        level=self.current_level()
        sport=self.picker(("All","Athletics","Games"),"All sports")
        output=BoxLayout(orientation="vertical",size_hint_y=None,spacing=dp(4))
        output.bind(minimum_height=output.setter("height"))
        def refresh(*_):
            output.clear_widgets()
            with get_connection() as db:
                service=EventPointsService(db)
                data=service.college_standings(
                    competition_level=level.text.upper() if level.text in ("Regional","State") else None,
                    sport_type=sport.text.lower() if sport.text in ("Athletics","Games") else None,
                    gender_category=None,
                )
            for i,r in enumerate(data,1):
                output.add_widget(self.line(f"{i}. {r['college_name']} ({r['college_code']}) — {r['total_points']} pts",54))
        for control in (level,sport): control.bind(text=refresh)
        refresh()
        self.set_screen("College standings",[level,sport,output])

    def show_fees(self, *_, selected_college=None):
        colleges = self.rows("SELECT id,college_code,name FROM colleges WHERE is_active=1 ORDER BY name")
        choices = {f"{r['college_code']} · {r['name']}": r["id"] for r in colleges}
        college = self.picker(choices, "Choose college")
        level = self.settings["meet_level"].upper()
        status = self.line("", 0)
        status.bind(texture_size=lambda w, size: setattr(w, "height", size[1] + dp(8) if w.text else 0))
        status.height = 0

        def card(title, amount, color):
            box = surface(BoxLayout(orientation="vertical", size_hint_y=None,
                                    padding=(dp(10), dp(9))), PANEL)
            box.bind(minimum_height=box.setter("height"))
            caption = self.line(title, 24, 13)
            value = self.line(f"₹{amount:,.2f}", 32, 18)
            value.bold = True
            value.color = rgba(color)
            box.add_widget(caption)
            box.add_widget(value)
            return box

        details = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8))
        details.bind(minimum_height=details.setter("height"))

        def calculate(*_):
            status.text = ""
            details.clear_widgets()
            cid = choices.get(college.text)
            if cid is None:
                return
            try:
                with get_connection() as db:
                    summary = PaymentService(db).college_summary(college_id=cid, competition_level=level)
                    eligible = FeeCalculationService(db).eligible_student_ids(cid, level)
                    rate = db.execute("SELECT amount_paise FROM fee_rules WHERE charge_code=?",
                                      (f"STUDENT_{level}",)).fetchone()[0]
                    students = db.execute("""SELECT id, pin_number, participant_name FROM students
                        WHERE college_id=? AND is_active=1 ORDER BY participant_name""", (cid,)).fetchall()
                receipts = {}
                for payment in summary["payments"]:
                    if not payment["is_voided"] and payment["charge_code"] == f"STUDENT_{level}":
                        receipts.setdefault(payment["notes"], []).append(payment)

                details.add_widget(strip(
                    card("Paid", summary["total_paid"], MINT),
                    card("Balance" if summary["complete"] else "Incomplete balance",
                         summary["total_balance"], "#FFD087"),
                ))
                balances = {sid: rate - sum(p["amount_paise"] for p in receipts.get(
                    f"PERSON_PAYMENT|STUDENT|{sid}|{level}", [])) for sid in eligible}
                controls, reset, with_checkbox = self.batch_controls(
                    college, lambda: self.show_fees(selected_college=cid), college_id=cid, balances=balances)
                search = self.field("Find eligible student by PIN or name")
                details.add_widget(search)
                for control in controls:
                    details.add_widget(control)
                results = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6))
                results.bind(minimum_height=results.setter("height"))
                details.add_widget(results)

                def change(marker, amount, name):
                    def commit():
                        try:
                            with get_connection() as db:
                                service = PaymentService(db)
                                if amount > 0:
                                    service.record_payment(college_id=cid, charge_code=f"STUDENT_{level}",
                                        amount=amount/100, level_code=level, notes=marker)
                                else:
                                    service.mark_person_unpaid(cid, marker)
                            calculate()
                        except Exception as exc:
                            self.report_error(status, exc)
                    prompt = (f"Record ₹{amount/100:,.2f} cash for {name}?" if amount > 0 else
                              f"Mark {name} unpaid and void their {level.title()} student receipts?")
                    self.confirm(prompt, commit)

                def refresh(*_, limit=20):
                    results.clear_widgets()
                    term = search.text.strip().casefold()
                    matches = [dict(s, college_code=college.text.split(" · ")[0]) for s in students
                               if s["id"] in eligible and term in f"{s['participant_name']} · {s['pin_number']}".casefold()]
                    if limit == 20:
                        reset(s for s in matches if balances[s["id"]] > 0)
                    for student in matches[:limit]:
                        sid = student["id"]
                        name = f"{student['participant_name']} · {student['pin_number']}"
                        marker = f"PERSON_PAYMENT|STUDENT|{sid}|{level}"
                        paid = receipts.get(marker, [])
                        amount = rate - sum(p["amount_paise"] for p in paid)
                        action = f"Collect ₹{amount/100:,.2f}" if amount > 0 else "Paid · Mark unpaid"
                        button = tile(f"{name}\n{action}",
                            lambda _, m=marker, a=amount, n=name: change(m, a, n), height=68, size=14)
                        results.add_widget(with_checkbox(sid, button) if amount > 0 else button)
                        for receipt in paid:
                            results.add_widget(self.line(f"{receipt['paid_on']}   ·   {receipt['receipt_number']}", 30, 13))
                    if len(matches) > limit:
                        results.add_widget(tile("Show more", lambda *_: refresh(limit=limit+20)))
                    if not matches:
                        results.add_widget(self.line("No eligible students match this selection."))
                search.bind(text=refresh)
                refresh()
            except Exception as exc:
                self.report_error(status, exc)
        college.bind(text=calculate)
        if selected_college is not None:
            college.text = next((name for name, key in choices.items() if key == selected_college), "Choose college")
        self.set_screen("College fees", [college, status, details])

    def show_rooms(self, *_):
        colleges=self.rows("SELECT id,college_code,name FROM colleges WHERE is_active=1 ORDER BY name")
        cmap={f"{r['college_code']} • {r['name']}":r['id'] for r in colleges}
        host=self.picker(cmap,"Host college")
        number,capacity=self.field("Room number"),self.field("Bed capacity")
        participant=self.picker(cmap,"Participating college")
        level=self.current_level()
        beds=self.field("Beds allocated")
        status=self.line("Room allocation is college-wise.",52)
        def create(*_):
            try:
                if host.text not in cmap or participant.text not in cmap or level.text not in ("Regional","State"):
                    raise ValueError("Choose host, participating college and level.")
                with get_connection() as db:
                    service=RoomAllocationService(db)
                    rid=service.create_room(host_college_id=cmap[host.text],room_number=number.text,student_capacity=int(capacity.text))
                    service.allocate_room(room_id=rid,participant_college_id=cmap[participant.text],
                                           competition_level=level.text,allocated_students=int(beds.text))
                status.text="Room created and beds allocated."
                self.show_rooms()
            except Exception as exc: self.report_error(status,exc)
        widgets=[self.line("Create room and allocate beds",42,17),host,number,capacity,
                 participant,level,beds,self.action("SAVE ROOM ALLOCATION",create),status]
        allocations=self.rows(
            "SELECT a.id,r.room_number,c.name AS college,a.allocated_beds,a.occupied_beds,cl.name AS level "
            "FROM room_allocations a JOIN accommodation_rooms r ON r.id=a.room_id "
            "JOIN colleges c ON c.id=a.participant_college_id JOIN competition_levels cl ON cl.id=a.competition_level_id "
            "ORDER BY r.room_number LIMIT 100"
        )
        allocation_map={f"Room {r['room_number']} • {r['college']} • {r['level']} ({r['occupied_beds']}/{r['allocated_beds']})":r for r in allocations}
        selected=self.picker(allocation_map,"Choose allocation to update occupancy")
        occupied=self.field("Occupied beds")
        def update_occupancy(*_):
            try:
                if selected.text not in allocation_map:
                    raise ValueError("Choose a room allocation.")
                with get_connection() as db:
                    count = int(occupied.text)
                    result = db.execute(
                        "UPDATE room_allocations SET occupied_beds=? WHERE id=? AND ? BETWEEN 0 AND allocated_beds",
                        (count, allocation_map[selected.text]["id"], count),
                    )
                    if result.rowcount != 1:
                        raise ValueError("Occupied beds must be between zero and the allocated capacity.")
                status.text="Room occupancy updated."
                self.show_rooms()
            except Exception as exc: self.report_error(status,exc)
        widgets.extend([self.line("Update occupancy",42,16),selected,occupied,
                        self.action("UPDATE OCCUPANCY",update_occupancy)])
        widgets.extend(self.line(f"Room {r['room_number']} • {r['college']} • {r['occupied_beds']}/{r['allocated_beds']} occupied • {r['level']}",56) for r in allocations)
        self.set_screen("Accommodation",widgets)

    def show_staff(self, *_):
        colleges=self.rows("SELECT id,college_code,name FROM colleges WHERE is_active=1 ORDER BY name")
        cmap={f"{r['college_code']} • {r['name']}":r['id'] for r in colleges}
        college=self.picker(cmap,"Choose college")
        name=self.field("Faculty full name")
        gender=self.picker(("Male","Female","Other"),"Gender")
        status=self.line("College-supplied staff records.",48)
        def add(*_):
            try:
                if college.text not in cmap:
                    raise ValueError("Choose a college.")
                with get_connection() as db:
                    StaffService(db).create_staff(college_id=cmap[college.text],full_name=name.text,
                        gender=gender.text if gender.text in ("Male","Female","Other") else None)
                status.text="Staff member added."
                self.show_staff()
            except Exception as exc: self.report_error(status,exc)
        widgets=[self.line("Add staff",42,17),college,name,gender,
                 self.action("ADD STAFF",add),status]
        staff=self.rows("SELECT s.id,s.full_name,s.staff_category,s.gender,c.college_code FROM staff_members s JOIN colleges c ON c.id=s.college_id WHERE s.is_active=1 ORDER BY s.full_name LIMIT 100")
        staff_map={f"{r['full_name']} • {r['college_code']} • #{r['id']}":r for r in staff
                   if r["staff_category"] == "PARTICIPATING_FACULTY"}
        staff_picker=self.picker(staff_map,"Select participating faculty")
        events=self.rows("SELECT id,event_name,gender_category FROM staff_events WHERE is_active=1 ORDER BY event_name")
        event_map={f"{r['event_name']} • {r['gender_category']}":r['id'] for r in events}
        event_picker=self.picker(event_map,"Select staff event")
        level_picker=self.current_level()
        def assign_staff(*_):
            try:
                person=staff_map.get(staff_picker.text)
                if not person or person["staff_category"]!="PARTICIPATING_FACULTY":
                    raise ValueError("Select a participating faculty member.")
                if event_picker.text not in event_map or level_picker.text not in ("Regional","State"):
                    raise ValueError("Select staff event and competition level.")
                with get_connection() as db:
                    StaffService(db).assign_event(
                        staff_id=person["id"],staff_event_id=event_map[event_picker.text],
                        competition_level=level_picker.text
                    )
                status.text="Faculty assigned to staff event."
                self.show_staff()
            except Exception as exc: self.report_error(status,exc)
        widgets += [self.line("Assign participating faculty to staff event",44,16),
                    staff_picker,event_picker,level_picker,
                    self.action("ASSIGN STAFF EVENT",assign_staff)]
        widgets.extend(self.line(f"{r['full_name']} • {r['college_code']}",52) for r in staff)
        self.set_screen("Staff management",widgets)

    def show_backup(self, *_):
        backup_dir = Path(self.user_data_dir) / "backups"
        status = self.line(
            "Backups are stored in this app's private storage. Copy them out before uninstalling IPSGM.",
            76,
        )
        listing = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(4))
        listing.bind(minimum_height=listing.setter("height"))
        backup_picker = self.picker((), "Choose a backup to restore")

        def refresh():
            listing.clear_widgets()
            files = sorted(backup_dir.glob("ipsgm-backup-*.sqlite3"), reverse=True) if backup_dir.exists() else []
            backup_picker.values = tuple(path.name for path in files)
            backup_picker.text = "Choose a backup to restore"
            if not files:
                listing.add_widget(self.line("No backups created yet.", 48))
            for path in files:
                listing.add_widget(self.line(f"{path.name} • {path.stat().st_size // 1024} KB", 44))
            return {path.name: path for path in files}

        backups = refresh()

        def make_backup(*_):
            nonlocal backups
            try:
                path = create_backup(get_database_path(), backup_dir)
                status.text = f"Backup created: {path.name}"
                backups = refresh()
            except Exception as exc:
                self.report_error(status, exc)

        def export_latest(*_):
            try:
                path = create_backup(get_database_path(), backup_dir)
                status.text = "Choose where to save the backup..."
                def completed(_path, error):
                    if error:
                        status.text = error
                    else:
                        status.text = f"Backup exported successfully: {path.name}"
                        refresh()
                export_backup_to_document(path, completed)
                backups.update(refresh())
            except Exception as exc:
                self.report_error(status, exc)

        def import_external(*_):
            status.text = "Choose an IPSGM SQLite backup..."
            def selected(path, error):
                nonlocal backups
                if error:
                    status.text = error
                    return
                content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
                content.add_widget(self.line(
                    "The selected file will replace the current database after validation. "
                    "A safety backup of the current database will be created first. Continue?",
                    100,
                ))
                actions = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
                popup = Popup(title="Confirm external backup restore", content=content, size_hint=(.92, .46))
                def confirm(*_):
                    popup.dismiss()
                    try:
                        safety = restore_backup(path, get_database_path(), backup_dir)
                        with get_connection() as db:
                            run_migrations(db)
                        status.text = (
                            "External backup restored successfully. "
                            f"Previous database: {safety.name if safety else 'not required'}."
                        )
                        backups = refresh()
                    except Exception as exc:
                        self.report_error(status, exc)
                    finally:
                        Path(path).unlink(missing_ok=True)
                actions.add_widget(self.action("CANCEL", lambda *_: (popup.dismiss(), Path(path).unlink(missing_ok=True))))
                actions.add_widget(self.action("RESTORE", confirm))
                content.add_widget(actions)
                popup.open()
            try:
                import_backup_from_document(selected)
            except Exception as exc:
                self.report_error(status, exc)

        def restore_selected(*_):
            path = backups.get(backup_picker.text)
            if not path:
                status.text = "Choose one of the available backups first."
                return
            content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
            content.add_widget(self.line(
                "Restoring replaces the current IPSGM database. A safety backup will be created first. Continue?",
                92,
            ))
            actions = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
            popup = Popup(title="Confirm database restore", content=content, size_hint=(.9, .42))
            def confirm(*_):
                nonlocal backups
                popup.dismiss()
                try:
                    safety = restore_backup(path, get_database_path(), backup_dir)
                    with get_connection() as db:
                        run_migrations(db)
                    status.text = (
                        f"Restored {path.name}. "
                        f"Previous database saved as {safety.name if safety else 'not required'}."
                    )
                    backups = refresh()
                except Exception as exc:
                    self.report_error(status, exc)
            actions.add_widget(self.action("CANCEL", lambda *_: popup.dismiss()))
            actions.add_widget(self.action("RESTORE", confirm))
            content.add_widget(actions)
            popup.open()

        widgets = [
            self.line("Database backup and restore", 48, 18),
            self.line("Create a consistent SQLite snapshot. Restoring validates the file and creates a safety copy of the current database first.", 84),
            self.action("CREATE BACKUP NOW", make_backup),
            self.action("EXPORT BACKUP TO DEVICE / CLOUD", export_latest),
            self.action("IMPORT BACKUP FROM DEVICE / CLOUD", import_external),
            self.line("Available local backups", 42, 16),
            listing,
            backup_picker,
            self.action("RESTORE SELECTED BACKUP", restore_selected),
            status,
            self.line(f"Private backup folder: {backup_dir}", 68),
            self.line("Local backups may be deleted when IPSGM is uninstalled. Export a copy to Downloads or cloud storage before uninstalling.", 82),
        ]
        self.set_screen("Database backup", widgets)

    def _ai_config_path(self):
        return Path(self.user_data_dir) / "ai_server.json"

    def _load_ai_config(self):
        path = self._ai_config_path()
        if not path.exists():
            return {"server_url": "", "provider": "OpenAI-compatible"}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return {
                "server_url": str(data.get("server_url", "")).strip(),
                "provider": data.get("provider", "OpenAI-compatible"),
            }
        except (OSError, ValueError, TypeError):
            return {"server_url": "", "provider": "OpenAI-compatible"}

    def show_ai_server(self, *_):
        config = self._load_ai_config()
        url_input = self.field("Server base URL, e.g. http://192.168.1.5:8080",
                               config["server_url"])
        provider = self.picker(
            ["OpenAI-compatible", "Ollama"],
            "Choose server type",
        )
        provider.text = config["provider"]
        status = self.line(
            "Not connected. Start the model server first, then enter its LAN address.",
            68,
        )

        def save_config(*_):
            base_url = url_input.text.strip().rstrip("/")
            if not base_url.startswith(("http://", "https://")):
                status.text = "Enter a complete URL beginning with http:// or https://."
                return None
            if provider.text not in {"OpenAI-compatible", "Ollama"}:
                status.text = "Choose a supported server type."
                return None
            data = {"server_url": base_url, "provider": provider.text}
            try:
                path = self._ai_config_path()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data, indent=2), encoding="utf-8")
                status.text = "Server settings saved on this device."
                return data
            except OSError as exc:
                status.text = f"Could not save settings: {exc}"
                return None

        def test_connection(*_):
            data = save_config()
            if not data:
                return
            endpoint = "/api/tags" if data["provider"] == "Ollama" else "/v1/models"
            target = data["server_url"] + endpoint
            status.text = f"Connecting to {target} ..."
            def success(_request, response):
                status.text = "Connection successful. The AI server responded."
            def failure(_request, response):
                code = getattr(response, "status", "unknown")
                status.text = f"Server responded with HTTP {code}. Check server type and endpoint."
            def error(_request, error):
                status.text = (
                    "Could not reach the server. Check the IP, port, Wi-Fi network, "
                    "server bind address and firewall."
                )
            try:
                UrlRequest(target, req_headers={"Accept": "application/json"},
                           on_success=success, on_failure=failure,
                           on_error=error, timeout=8, method="GET")
            except Exception as exc:
                status.text = f"Connection test failed: {exc}"

        widgets = [
            self.line("Connect an external AI model server", 48, 18),
            self.line("Run the model server on this phone, laptop or another device. "
                      "Connect both devices to the same network and enter its LAN URL.", 78),
            self.line("Server URL", 32),
            url_input,
            self.line("Server API type", 32),
            provider,
            self.action("SAVE SERVER SETTINGS", save_config),
            self.action("TEST CONNECTION", test_connection),
            status,
            self.line("Supports model discovery and chat through OpenAI-compatible and Ollama APIs. "
                      "IPSGM-specific AI actions are a separate future feature.", 78),
            self.line("Security: use a trusted private network. Do not expose an unauthenticated "
                      "model server directly to the public internet.", 72),
        ]
        self.set_screen("AI server connection", widgets)

    def show_ai_chat(self, *_):
        config = self._load_ai_config()
        if not config.get("server_url"):
            self.set_screen("AI Chat", [
                self.line("No AI server configured.", 52, 17),
                self.line("Open AI Server, enter your model server address and test the connection first.", 70),
                self.action("OPEN AI SERVER", self.show_ai_server),
            ])
            return

        model = self.picker((), "Select a model")
        prompt = self.field("Ask the connected model...", multiline=True)
        status = self.line("Load available models from the configured server.", 52)
        transcript = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6))
        transcript.bind(minimum_height=transcript.setter("height"))
        scroll = ScrollView(size_hint_y=None, height=dp(300), do_scroll_x=False)
        scroll.add_widget(transcript)
        history = []
        request_state = {"busy": False}

        def append_message(role, content):
            safe_content = str(content).replace("[", "[lb]")
            label = Label(
                text=f"[b]{role}[/b]\n{safe_content}",
                markup=True,
                size_hint_y=None,
                height=dp(max(62, min(240, 42 + len(str(content)) // 2))),
                halign="left",
                valign="top",
            )
            label.bind(size=lambda widget, size: setattr(widget, "text_size", (size[0], None)))
            transcript.add_widget(label)
            scroll.scroll_y = 0

        def endpoint(path):
            return config["server_url"].rstrip("/") + path

        def set_busy(busy):
            request_state["busy"] = busy
            send_button.disabled = busy
            refresh_button.disabled = busy
            clear_button.disabled = busy

        def load_models(*_):
            if request_state["busy"]:
                return
            provider = config.get("provider", "OpenAI-compatible")
            path = "/api/tags" if provider == "Ollama" else "/v1/models"
            status.text = "Loading models..."

            def success(_req, response):
                try:
                    items = response.get("models", []) if provider == "Ollama" else response.get("data", [])
                    names = [
                        str(item.get("name") if provider == "Ollama" else item.get("id"))
                        for item in items
                    ]
                    names = [name for name in names if name]
                    model.values = tuple(names)
                    if names:
                        if model.text not in names:
                            model.text = names[0]
                        status.text = f"{len(names)} model(s) available."
                    else:
                        model.text = "Select a model"
                        status.text = "Server responded, but no models were found."
                except Exception as exc:
                    status.text = f"Could not read model list: {exc}"

            def failure(_req, response):
                status.text = f"Model list request failed (HTTP {getattr(response, 'status', '?')})."

            def error(_req, _error):
                status.text = "Cannot reach model server. Check AI Server settings and network."

            try:
                UrlRequest(
                    endpoint(path),
                    req_headers={"Accept": "application/json"},
                    on_success=success,
                    on_failure=failure,
                    on_error=error,
                    timeout=12,
                    method="GET",
                )
            except Exception as exc:
                status.text = f"Could not request models: {exc}"

        def clear_conversation(*_):
            if request_state["busy"]:
                return
            history.clear()
            transcript.clear_widgets()
            status.text = "Conversation cleared. Your next message starts a fresh context."

        def send(*_):
            if request_state["busy"]:
                return
            question = prompt.text.strip()
            if not question:
                status.text = "Enter a message first."
                return
            if not model.text or model.text == "Select a model":
                status.text = "Load and select a model first."
                return

            provider = config.get("provider", "OpenAI-compatible")
            selected_model = model.text
            history.append({"role": "user", "content": question})
            append_message("You", question)
            prompt.text = ""
            status.text = f"Waiting for {selected_model}..."
            set_busy(True)

            if provider == "Ollama":
                url = endpoint("/api/chat")
                payload = {"model": selected_model, "messages": history, "stream": False}
            else:
                url = endpoint("/v1/chat/completions")
                payload = {"model": selected_model, "messages": history, "stream": False}

            def success(_req, response):
                try:
                    answer = (
                        response.get("message", {}).get("content", "")
                        if provider == "Ollama"
                        else response.get("choices", [{}])[0].get("message", {}).get("content", "")
                    )
                    if not answer:
                        raise ValueError("The model returned an empty response.")
                    history.append({"role": "assistant", "content": answer})
                    append_message("AI", answer)
                    status.text = f"Response received from {selected_model}."
                except Exception as exc:
                    history.pop()
                    status.text = f"Could not read model response: {exc}"
                finally:
                    set_busy(False)

            def failure(_req, response):
                if history and history[-1].get("role") == "user":
                    history.pop()
                status.text = (
                    f"Chat request failed (HTTP {getattr(response, 'status', '?')}). "
                    "Check the model name and server API."
                )
                set_busy(False)

            def error(_req, _error):
                if history and history[-1].get("role") == "user":
                    history.pop()
                status.text = "Connection lost while waiting for the model. Try again."
                set_busy(False)

            try:
                UrlRequest(
                    url,
                    req_body=json.dumps(payload),
                    req_headers={"Content-Type": "application/json", "Accept": "application/json"},
                    on_success=success,
                    on_failure=failure,
                    on_error=error,
                    timeout=180,
                    method="POST",
                )
            except Exception as exc:
                if history and history[-1].get("role") == "user":
                    history.pop()
                status.text = f"Could not send message: {exc}"
                set_busy(False)

        refresh_button = self.action("LOAD / REFRESH MODELS", load_models)
        clear_button = self.action("CLEAR CONVERSATION", clear_conversation)
        send_button = self.action("SEND MESSAGE", send)
        widgets = [
            self.line("Chat with your own hosted AI model", 48, 18),
            self.line(f"Server: {config['server_url']}", 48),
            model,
            refresh_button,
            scroll,
            prompt,
            send_button,
            clear_button,
            status,
            self.line(
                "Messages are sent directly to your configured server. The model runs on that server, not inside IPSGM.",
                72,
            ),
        ]
        self.set_screen("AI Chat", widgets)
        load_models()

    def on_pause(self):
        return True

    def on_stop(self):
        self._cleanup_import_temp()


if __name__ == "__main__":
    IPSGMMobileApp().run()
