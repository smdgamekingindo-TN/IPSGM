from __future__ import annotations

import csv
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from ipsgm.database.connection import get_connection
from ipsgm.repositories.student_repository import StudentRepository
from ipsgm.services.college_service import CollegeService
from ipsgm.services.event_service import EventService
from ipsgm.services.student_service import StudentService
from ipsgm.services.participant_assignment_service import ParticipantAssignmentService
from ipsgm.services.participant_import_service import ParticipantImportService
from ipsgm.services.staff_service import StaffService
from ipsgm.services.fee_calculation_service import FeeCalculationService
from ipsgm.services.payment_service import PaymentService
from ipsgm.services.room_allocation_service import RoomAllocationService
from ipsgm.services.event_points_service import EventPointsService



class WorkspaceWindow(ctk.CTkToplevel):
    """Single-workspace navigation: hide the dashboard and restore it on Back/close."""

    def __init__(self, master):
        super().__init__(master)
        self._dashboard = master
        master.withdraw()
        self.configure(fg_color=("#F4F6FA", "#111827"))
        self.protocol("WM_DELETE_WINDOW", self.go_back)
        header = ctk.CTkFrame(self, corner_radius=0, fg_color=("#17243A", "#101827"), height=58)
        header.pack(fill="x")
        header.pack_propagate(False)
        ctk.CTkButton(
            header, text="←  Back to Dashboard", command=self.go_back,
            width=175, height=34, corner_radius=8,
            fg_color=("#2A3B57", "#25344C"), hover_color=("#405775", "#344862"),
            text_color="#FFFFFF",
        ).pack(side="left", padx=14, pady=10)
        ctk.CTkLabel(
            header, text="IPSGM  /  WORKSPACE",
            font=ctk.CTkFont(size=12, weight="bold"), text_color="#DCE6F4",
        ).pack(side="right", padx=18)

    def go_back(self):
        dashboard = self._dashboard
        self.destroy()
        if dashboard is not None and dashboard.winfo_exists():
            dashboard.deiconify()
            dashboard.lift()
            if hasattr(dashboard, "refresh_colleges"):
                dashboard.refresh_colleges()


class StudentManagementWindow(WorkspaceWindow):
    def __init__(self, master):
        super().__init__(master)
        self.title("Participant Management")
        self.geometry("1180x760")
        self.minsize(760, 500)
        self.college_service = CollegeService()
        self.colleges = self.college_service.list_colleges()
        self.college_lookup = {f"{row['college_code']} · {row['name']}": row["id"] for row in self.colleges}
        self.event_lookup = {}
        self.selected_student_id = None
        self._build()
        self.refresh_students()

    def _build(self):
        ctk.CTkLabel(self, text="Participant Management", font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 3))
        ctk.CTkLabel(self, text="Manage participant records imported from college workbooks.").pack(anchor="w", padx=20, pady=(0, 12))

        form = ctk.CTkFrame(self)
        form.pack(fill="x", padx=20, pady=(0, 12))
        self.college_var = tk.StringVar(value=next(iter(self.college_lookup), ""))
        self.pin_entry = ctk.CTkEntry(form, placeholder_text="PIN number", state="disabled")
        self.name_entry = ctk.CTkEntry(form, placeholder_text="Participant name")
        self.dob_entry = ctk.CTkEntry(form, placeholder_text="DOB (YYYY-MM-DD)")
        self.branch_entry = ctk.CTkEntry(form, placeholder_text="Year / Branch")
        self.mobile_entry = ctk.CTkEntry(form, placeholder_text="Mobile")
        self.gender_var = tk.StringVar(value="Male")
        self.regular_var = tk.StringVar(value="Unknown")
        self.training_var = tk.StringVar(value="Unknown")
        self.training_schedule_var = tk.StringVar(value="Unknown")

        ctk.CTkLabel(form, text="College").grid(row=0, column=0, sticky="w", padx=8, pady=(10, 2))
        self.college_menu = ctk.CTkOptionMenu(form, values=list(self.college_lookup) or ["No colleges added"], variable=self.college_var, width=270, state="disabled")
        self.college_menu.grid(row=1, column=0, padx=8, pady=(0, 8), sticky="ew")
        for col, widget in enumerate((self.pin_entry, self.name_entry, self.dob_entry), start=1):
            widget.grid(row=1, column=col, padx=8, pady=(22, 8), sticky="ew")
        self.branch_entry.grid(row=1, column=4, padx=8, pady=(22, 8), sticky="ew")
        self.mobile_entry.grid(row=1, column=5, padx=8, pady=(22, 8), sticky="ew")
        ctk.CTkOptionMenu(form, values=["Male", "Female", "Other"], variable=self.gender_var, width=110).grid(row=2, column=1, padx=8, pady=8, sticky="w")
        ctk.CTkOptionMenu(form, values=["Yes", "No", "Unknown"], variable=self.regular_var, width=100).grid(row=2, column=2, padx=8, pady=8, sticky="w")
        ctk.CTkOptionMenu(form, values=["Yes", "No", "Unknown"], variable=self.training_var, width=100).grid(row=2, column=3, padx=8, pady=8, sticky="w")
        ctk.CTkOptionMenu(form, values=["Yes", "No", "Unknown"], variable=self.training_schedule_var, width=100).grid(row=2, column=4, padx=8, pady=8, sticky="w")
        for col, label in enumerate(("Gender", "Regular student?", "Industrial training?", "Training in academic schedule?"), start=1):
            ctk.CTkLabel(form, text=label).grid(row=3, column=col, sticky="w", padx=8, pady=(0, 8))
        for col in range(6):
            form.grid_columnconfigure(col, weight=1)

        actions = ctk.CTkFrame(form, fg_color="transparent")
        actions.grid(row=4, column=0, columnspan=6, sticky="w", padx=8, pady=(0, 10))
        self.save_button = ctk.CTkButton(actions, text="Select a Participant to Edit", command=self.save_student, state="disabled")
        self.save_button.pack(side="left", padx=(0, 8))
        ctk.CTkButton(actions, text="Deactivate Selected", command=self.deactivate_selected, fg_color="#A33B3B").pack(side="left", padx=4)
        ctk.CTkButton(actions, text="Clear", command=self.clear_form, fg_color="gray").pack(side="left", padx=4)

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 8))
        self.search_entry = ctk.CTkEntry(toolbar, placeholder_text="Search PIN or participant name", width=320)
        self.search_entry.pack(side="left")
        self.search_entry.bind("<KeyRelease>", lambda _event: self.refresh_students())
        self.level_var = tk.StringVar(value="Regional")
        ctk.CTkOptionMenu(toolbar, values=["Regional", "State"], variable=self.level_var, width=120).pack(side="left", padx=8)
        ctk.CTkButton(toolbar, text="Check Eligibility", command=self.check_eligibility, width=145).pack(side="left", padx=4)
        self.event_var = tk.StringVar(value="No events available")
        self.event_menu = ctk.CTkOptionMenu(toolbar, values=["No events available"], variable=self.event_var, width=230)
        self.event_menu.pack(side="left", padx=6)
        ctk.CTkButton(toolbar, text="Assign Selected Participant", command=self.assign_selected_participant, width=190).pack(side="left", padx=4)
        self.count_label = ctk.CTkLabel(toolbar, text="0 participants")
        self.count_label.pack(side="right")

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 16))
        columns = ("pin", "name", "college", "gender", "dob", "branch", "mobile")
        self.table = ttk.Treeview(frame, columns=columns, show="headings")
        headings = {"pin": ("PIN", 150), "name": ("Participant", 220), "college": ("College", 260), "gender": ("Gender", 90), "dob": ("Date of birth", 120), "branch": ("Year / Branch", 130), "mobile": ("Mobile", 120)}
        for key, (label, width) in headings.items():
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        self.table.bind("<<TreeviewSelect>>", self.on_student_selected)

    def _bool_value(self, value):
        return True if value == "Yes" else False if value == "No" else None

    def save_student(self):
        if self.selected_student_id is None:
            messagebox.showwarning("Select a participant", "Participant records are imported from college workbooks. Select an existing participant to edit.", parent=self)
            return
        try:
            payload = {
                "participant_name": self.name_entry.get(),
                "gender": self.gender_var.get(),
                "date_of_birth": self.dob_entry.get(),
                "year_or_branch": self.branch_entry.get(),
                "mobile": self.mobile_entry.get(),
                "regular_student": self._bool_value(self.regular_var.get()),
                "industrial_training": self._bool_value(self.training_var.get()),
                "industrial_training_in_academic_schedule": self._bool_value(self.training_schedule_var.get()),
            }
            with get_connection() as connection:
                service = StudentService(connection)
                service.update_student(self.selected_student_id, payload)
                message = "Participant record updated."
            self.clear_form()
            self.refresh_students()
            messagebox.showinfo("Participant saved", message, parent=self)
        except ValueError as exc:
            messagebox.showerror("Validation error", str(exc), parent=self)
        except Exception as exc:
            messagebox.showerror("Database error", str(exc), parent=self)

    def on_student_selected(self, _event=None):
        selection = self.table.selection()
        if not selection:
            return
        student_id = int(selection[0])
        try:
            with get_connection() as connection:
                row = StudentRepository(connection).get(student_id)
            if row is None or not row["is_active"]:
                return
            self.selected_student_id = student_id
            self.college_var.set(next(
                (label for label, value in self.college_lookup.items() if value == row["college_id"]),
                self.college_var.get(),
            ))
            self.pin_entry.configure(state="normal")
            self.pin_entry.delete(0, "end")
            self.pin_entry.insert(0, row["pin_number"])
            self.pin_entry.configure(state="disabled")
            for entry, value in (
                (self.name_entry, row["participant_name"]),
                (self.dob_entry, row["date_of_birth"]),
                (self.branch_entry, row["year_or_branch"]),
                (self.mobile_entry, row["mobile"]),
            ):
                entry.delete(0, "end")
                entry.insert(0, value or "")
            self.gender_var.set(row["gender"] or "Male")
            self.regular_var.set("Unknown" if row["regular_student"] is None else "Yes" if row["regular_student"] else "No")
            self.training_var.set("Unknown" if row["industrial_training"] is None else "Yes" if row["industrial_training"] else "No")
            self.training_schedule_var.set("Unknown" if row["industrial_training_in_academic_schedule"] is None else "Yes" if row["industrial_training_in_academic_schedule"] else "No")
            self.save_button.configure(text="Update Participant", state="normal")
        except Exception as exc:
            messagebox.showerror("Participant load failed", str(exc), parent=self)

    def deactivate_selected(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select a participant", "Select a participant row first.", parent=self)
            return
        if not messagebox.askyesno(
            "Confirm deactivation",
            "Deactivate this participant? Existing event assignment history will be retained.",
            parent=self,
        ):
            return
        try:
            with get_connection() as connection:
                StudentService(connection).deactivate_student(int(selection[0]))
            self.clear_form()
            self.refresh_students()
        except Exception as exc:
            messagebox.showerror("Participant deactivation failed", str(exc), parent=self)

    def clear_form(self):
        self.selected_student_id = None
        self.pin_entry.configure(state="normal")
        self.pin_entry.configure(state="disabled")
        self.save_button.configure(text="Select a Participant to Edit", state="disabled")
        for entry in (self.pin_entry, self.name_entry, self.dob_entry, self.branch_entry, self.mobile_entry):
            entry.delete(0, "end")

    def refresh_students(self):
        if not hasattr(self, "table"):
            return
        try:
            with get_connection() as connection:
                rows = StudentRepository(connection).list(search=self.search_entry.get())
            self.table.delete(*self.table.get_children())
            for row in rows:
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["pin_number"], row["participant_name"], row["college_name"],
                    row["gender"] or "", row["date_of_birth"] or "",
                    row["year_or_branch"] or "", row["mobile"] or "",
                ))
            self.count_label.configure(text=f"{len(rows)} participants")
            with get_connection() as connection:
                events = EventService(connection).list_events()
            self.event_lookup = {f"{row['event_code']} · {row['event_name']}": row["id"] for row in events}
            options = list(self.event_lookup) or ["No events available"]
            self.event_menu.configure(values=options, state="normal" if self.event_lookup else "disabled")
            self.event_var.set(options[0])
        except Exception as exc:
            messagebox.showerror("Database error", str(exc), parent=self)

    def assign_selected_participant(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select a participant", "Select an imported participant first.", parent=self)
            return
        event_id = self.event_lookup.get(self.event_var.get())
        if event_id is None:
            messagebox.showwarning("No events", "Create an event before assigning participants.", parent=self)
            return
        try:
            with get_connection() as connection:
                outcome = ParticipantAssignmentService(connection).assign(
                    student_id=int(selection[0]), event_id=event_id,
                    competition_level=self.level_var.get(),
                )
            messagebox.showinfo(
                "Participant assigned",
                f"Participant assigned to the event.\nChest number: {outcome['chest_number']}\nEligibility: {outcome['eligibility']['status']}",
                parent=self,
            )
        except ValueError as exc:
            messagebox.showerror("Assignment blocked", str(exc), parent=self)
        except Exception as exc:
            messagebox.showerror("Assignment failed", str(exc), parent=self)

    def check_eligibility(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select a student", "Select a participant row first.", parent=self)
            return
        try:
            with get_connection() as connection:
                result = StudentService(connection).evaluate_eligibility(int(selection[0]), self.level_var.get())
            details = [f"Status: {result['status']}", "", *[f"PASS: {item}" for item in result["passed"]], *[f"ERROR: {item}" for item in result["errors"]], *[f"REVIEW: {item}" for item in result["reviews"]]]
            messagebox.showinfo("Eligibility result", "\n".join(details), parent=self)
        except Exception as exc:
            messagebox.showerror("Eligibility check failed", str(exc), parent=self)


class EventManagementWindow(WorkspaceWindow):
    """Read-only catalogue of events and capacities defined by the official guidelines."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Official Event Catalogue")
        self.geometry("980x680")
        self.minsize(760, 500)
        self._build()
        self.refresh_events()

    def _build(self):
        ctk.CTkLabel(self, text="Official Event Catalogue", font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 3))
        ctk.CTkLabel(self, text="Fixed 2026–27 events from the IPSGM guidelines. Event definitions and participation limits are managed by the application, not added ad hoc.", wraplength=900, text_color=("gray40", "gray70")).pack(anchor="w", padx=20, pady=(0, 12))
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 8))
        self.search_entry = ctk.CTkEntry(toolbar, placeholder_text="Search event name or code", width=300)
        self.search_entry.pack(side="left")
        self.search_entry.bind("<KeyRelease>", lambda _event: self.refresh_events())
        ctk.CTkButton(toolbar, text="Refresh", command=self.refresh_events, width=100).pack(side="left", padx=8)
        self.count_label = ctk.CTkLabel(toolbar, text="0 events")
        self.count_label.pack(side="right")
        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        columns = ("name", "category", "gender", "players", "substitutes")
        self.table = ttk.Treeview(frame, columns=columns, show="headings")
        for key, label, width in (
            ("name", "Official event", 320), ("category", "Category", 130),
            ("gender", "Boys / Girls", 110), ("players", "Players on field", 120),
            ("substitutes", "Substitutes", 110),
        ):
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=75)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)

    def refresh_events(self):
        if not hasattr(self, "table"):
            return
        query = self.search_entry.get().strip().casefold()
        try:
            with get_connection() as connection:
                rows = connection.execute(
                    """SELECT e.id, e.event_code, e.event_name, e.sport_type,
                              e.event_type, e.gender_category,
                              l.max_on_field, l.max_substitutes
                       FROM events e
                       LEFT JOIN event_participation_limits l ON l.event_id=e.id
                       WHERE e.is_active=1
                       ORDER BY e.sport_type, e.gender_category, e.event_name"""
                ).fetchall()
            self.table.delete(*self.table.get_children())
            shown = 0
            for row in rows:
                if query and query not in row["event_name"].casefold() and query not in row["event_code"].casefold():
                    continue
                category = "Athletics · " + (row["event_type"] or "").title() if row["sport_type"] == "athletics" else "Games"
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["event_name"], category, row["gender_category"],
                    row["max_on_field"] if row["max_on_field"] is not None else "—",
                    row["max_substitutes"] if row["max_substitutes"] is not None else "—",
                ))
                shown += 1
            self.count_label.configure(text=f"{shown} official events")
        except Exception as exc:
            messagebox.showerror("Event catalogue failed", str(exc), parent=self)


class ImportHistoryWindow(WorkspaceWindow):
    """Read-only overview of completed participant workbook import batches."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Participant Import History")
        self.geometry("1120x620")
        self.minsize(760, 500)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {"All colleges": None}
        self.college_options.update({
            f"{row['college_code']} · {row['name']}": row["id"]
            for row in self.colleges
        })
        self._build()
        self.refresh_batches()

    def _build(self):
        ctk.CTkLabel(
            self, text="Participant Import History",
            font=ctk.CTkFont(size=24, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(
            self, text="Audit overview for participant workbook imports. Counts are stored per worksheet batch.",
        ).pack(anchor="w", padx=20, pady=(0, 12))
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 10))
        self.college_var = tk.StringVar(value="All colleges")
        ctk.CTkOptionMenu(
            toolbar, values=list(self.college_options), variable=self.college_var,
            command=lambda _value: self.refresh_batches(), width=340,
        ).pack(side="left")
        self.search_entry = ctk.CTkEntry(toolbar, placeholder_text="Search file or worksheet", width=300)
        self.search_entry.pack(side="left", padx=8)
        self.search_entry.bind("<KeyRelease>", lambda _event: self.refresh_batches())
        ctk.CTkButton(toolbar, text="Refresh", command=self.refresh_batches, width=90).pack(side="left")
        self.count_label = ctk.CTkLabel(toolbar, text="0 batches")
        self.count_label.pack(side="right")

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        columns = ("date", "college", "file", "sheet", "status", "total", "inserted", "duplicates", "invalid")
        self.table = ttk.Treeview(frame, columns=columns, show="headings")
        headings = {
            "date": ("Created", 145), "college": ("College", 210),
            "file": ("Source file", 190), "sheet": ("Worksheet", 130),
            "status": ("Status", 145), "total": ("Rows", 65),
            "inserted": ("Inserted", 75), "duplicates": ("Duplicates", 85),
            "invalid": ("Invalid", 70),
        }
        for key, (label, width) in headings.items():
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=55, anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)

    def refresh_batches(self):
        selected_college = self.college_options.get(self.college_var.get())
        query = self.search_entry.get().strip().casefold()
        try:
            with get_connection() as connection:
                rows = ParticipantImportService(connection).list_batches(selected_college)
            self.table.delete(*self.table.get_children())
            shown = 0
            for row in rows:
                if query and query not in row["source_file"].casefold() and query not in row["source_sheet"].casefold():
                    continue
                self.table.insert("", "end", iid=row["id"], values=(
                    row["created_at"], f'{row["college_code"]} · {row["college_name"]}',
                    row["source_file"], row["source_sheet"], row["status"],
                    row["total_rows"], row["inserted_rows"], row["duplicate_rows"],
                    row["invalid_rows"],
                ))
                shown += 1
            self.count_label.configure(text=f"{shown} batches")
        except Exception as exc:
            messagebox.showerror("Import history failed", str(exc), parent=self)


class ParticipantAssignmentWindow(WorkspaceWindow):
    """Operator view of current participant-to-event assignments."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Participant Event Assignments")
        self.geometry("1240x680")
        self.minsize(760, 500)
        self.colleges = CollegeService().list_colleges()
        with get_connection() as connection:
            self.events = EventService(connection).list_events()
        self.college_options = {"All colleges": None}
        self.college_options.update({f'{row["college_code"]} · {row["name"]}': row["id"] for row in self.colleges})
        self.event_options = {"All events": None}
        self.event_options.update({f'{row["event_code"]} · {row["event_name"]}': row["id"] for row in self.events})
        self._build()
        self.refresh_assignments()

    def _build(self):
        ctk.CTkLabel(self, text="Participant Event Assignments", font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(self, text="Assignments are created and maintained by the IPSGM operator from college-submitted participant data.").pack(anchor="w", padx=20, pady=(0, 12))
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 10))
        self.college_var = tk.StringVar(value="All colleges")
        self.event_var = tk.StringVar(value="All events")
        self.level_var = tk.StringVar(value="All levels")
        ctk.CTkOptionMenu(toolbar, values=list(self.college_options), variable=self.college_var, command=lambda _v: self.refresh_assignments(), width=245).pack(side="left", padx=(0, 6))
        ctk.CTkOptionMenu(toolbar, values=list(self.event_options), variable=self.event_var, command=lambda _v: self.refresh_assignments(), width=225).pack(side="left", padx=6)
        ctk.CTkOptionMenu(toolbar, values=["All levels", "Regional", "State"], variable=self.level_var, command=lambda _v: self.refresh_assignments(), width=125).pack(side="left", padx=6)
        self.search_entry = ctk.CTkEntry(toolbar, placeholder_text="Search PIN, name or chest number", width=230)
        self.search_entry.pack(side="left", padx=6)
        self.search_entry.bind("<KeyRelease>", lambda _event: self.refresh_assignments())
        ctk.CTkButton(toolbar, text="Refresh", command=self.refresh_assignments, width=85).pack(side="left", padx=6)
        ctk.CTkButton(toolbar, text="Unassign Selected", command=self.unassign_selected, fg_color="#A33B3B", width=140).pack(side="left", padx=6)
        self.count_label = ctk.CTkLabel(toolbar, text="0 assignments")
        self.count_label.pack(side="right")

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        columns = ("chest", "pin", "participant", "college", "event", "level", "assigned")
        self.table = ttk.Treeview(frame, columns=columns, show="headings")
        headings = {
            "chest": ("Chest number", 145), "pin": ("PIN", 140),
            "participant": ("Participant", 190), "college": ("College", 220),
            "event": ("Event", 190), "level": ("Level", 90), "assigned": ("Assigned at", 145),
        }
        for key, (label, width) in headings.items():
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70, anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)

    def refresh_assignments(self):
        college_id = self.college_options.get(self.college_var.get())
        event_id = self.event_options.get(self.event_var.get())
        level = None if self.level_var.get() == "All levels" else self.level_var.get()
        try:
            with get_connection() as connection:
                rows = ParticipantAssignmentService(connection).list_assignments(
                    college_id=college_id, event_id=event_id,
                    competition_level=level, search=self.search_entry.get(),
                )
            self.table.delete(*self.table.get_children())
            for row in rows:
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["chest_number"] or "", row["pin_number"], row["participant_name"],
                    f'{row["college_code"]} · {row["college_name"]}',
                    f'{row["event_code"]} · {row["event_name"]}',
                    row["competition_level"].title(), row["assigned_at"],
                ))
            self.count_label.configure(text=f"{len(rows)} assignments")
        except Exception as exc:
            messagebox.showerror("Assignment list failed", str(exc), parent=self)

    def unassign_selected(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select an assignment", "Select an assignment row first.", parent=self)
            return
        if not messagebox.askyesno("Confirm unassignment", "Remove this participant from the event? Assignment history and chest number will be retained.", parent=self):
            return
        try:
            with get_connection() as connection:
                ParticipantAssignmentService(connection).unassign(int(selection[0]))
            self.refresh_assignments()
        except Exception as exc:
            messagebox.showerror("Unassignment failed", str(exc), parent=self)


class StaffManagementWindow(WorkspaceWindow):
    """Manage college-supplied faculty and assign participating faculty to staff games."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Faculty & Staff Management")
        self.geometry("1180x700")
        self.minsize(760, 500)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {
            f'{row["college_code"]} · {row["name"]}': row["id"] for row in self.colleges
        }
        self.staff_event_options = {}
        self._build()
        self.refresh_staff()

    def _build(self):
        ctk.CTkLabel(self, text="Faculty & Staff Management", font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(self, text="Maintain participating faculty and officiating staff supplied by each college.").pack(anchor="w", padx=20, pady=(0, 12))
        form = ctk.CTkFrame(self)
        form.pack(fill="x", padx=20, pady=(0, 10))
        self.college_var = tk.StringVar(value=next(iter(self.college_options), ""))
        self.name_entry = ctk.CTkEntry(form, placeholder_text="Staff full name", width=220)
        self.code_entry = ctk.CTkEntry(form, placeholder_text="Staff code (optional)", width=150)
        self.designation_entry = ctk.CTkEntry(form, placeholder_text="Designation", width=150)
        self.mobile_entry = ctk.CTkEntry(form, placeholder_text="Mobile", width=140)
        ctk.CTkOptionMenu(form, values=list(self.college_options) or ["No colleges"], variable=self.college_var, width=250, state="normal" if self.college_options else "disabled").grid(row=0, column=0, padx=6, pady=10)
        self.name_entry.grid(row=0, column=1, padx=6, pady=10)
        self.code_entry.grid(row=0, column=2, padx=6, pady=10)
        self.designation_entry.grid(row=0, column=3, padx=6, pady=10)
        self.mobile_entry.grid(row=0, column=4, padx=6, pady=10)
        self.gender_var = tk.StringVar(value="Male")
        self.category_var = tk.StringVar(value="Participating Faculty")
        ctk.CTkOptionMenu(form, values=["Male", "Female", "Other"], variable=self.gender_var, width=110).grid(row=1, column=1, padx=6, pady=(0, 10))
        ctk.CTkOptionMenu(form, values=["Participating Faculty", "Officiating"], variable=self.category_var, width=190).grid(row=1, column=2, padx=6, pady=(0, 10))
        ctk.CTkButton(form, text="Add Staff Record", command=self.add_staff, width=150).grid(row=1, column=3, padx=6, pady=(0, 10), sticky="w")

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 8))
        self.level_var = tk.StringVar(value="Regional")
        self.event_var = tk.StringVar(value="Select staff event")
        self.event_menu = ctk.CTkOptionMenu(toolbar, values=["Select staff event"], variable=self.event_var, width=260)
        self.event_menu.pack(side="left")
        ctk.CTkOptionMenu(toolbar, values=["Regional", "State"], variable=self.level_var, width=120).pack(side="left", padx=6)
        ctk.CTkButton(toolbar, text="Assign Selected to Staff Event", command=self.assign_selected, width=220).pack(side="left", padx=6)
        ctk.CTkButton(toolbar, text="Refresh", command=self.refresh_staff, width=90).pack(side="left", padx=6)
        self.count_label = ctk.CTkLabel(toolbar, text="0 staff")
        self.count_label.pack(side="right")

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        columns = ("name", "college", "gender", "category", "designation", "mobile")
        self.table = ttk.Treeview(frame, columns=columns, show="headings")
        for key, label, width in (
            ("name", "Staff name", 200), ("college", "College", 260),
            ("gender", "Gender", 90), ("category", "Staff category", 180),
            ("designation", "Designation", 160), ("mobile", "Mobile", 130),
        ):
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        self.table.bind("<<TreeviewSelect>>", lambda _event: self.refresh_staff_events())

    def add_staff(self):
        college_id = self.college_options.get(self.college_var.get())
        if college_id is None:
            messagebox.showwarning("Select college", "Add and select a college first.", parent=self)
            return
        try:
            category = "PARTICIPATING_FACULTY" if self.category_var.get() == "Participating Faculty" else "OFFICIATING"
            with get_connection() as connection:
                StaffService(connection).create_staff(
                    college_id=college_id, full_name=self.name_entry.get(),
                    staff_code=self.code_entry.get() or None,
                    designation=self.designation_entry.get() or None,
                    mobile=self.mobile_entry.get() or None,
                    gender=self.gender_var.get(), staff_category=category,
                )
            self.name_entry.delete(0, "end")
            self.code_entry.delete(0, "end")
            self.designation_entry.delete(0, "end")
            self.mobile_entry.delete(0, "end")
            self.refresh_staff()
        except Exception as exc:
            messagebox.showerror("Staff record failed", str(exc), parent=self)

    def refresh_staff(self):
        try:
            with get_connection() as connection:
                rows = StaffService(connection).list_staff()
            self.table.delete(*self.table.get_children())
            for row in rows:
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["full_name"], f'{row["college_code"]} · {row["college_name"]}',
                    row["gender"] or "", row["staff_category"].replace("_", " ").title(),
                    row["designation"] or "", row["mobile"] or "",
                ))
            self.count_label.configure(text=f"{len(rows)} staff")
            self.refresh_staff_events()
        except Exception as exc:
            messagebox.showerror("Staff list failed", str(exc), parent=self)

    def refresh_staff_events(self):
        selection = self.table.selection() if hasattr(self, "table") else ()
        if not selection:
            self.staff_event_options = {}
            self.event_menu.configure(values=["Select a staff member first"], state="disabled")
            self.event_var.set("Select a staff member first")
            return
        try:
            with get_connection() as connection:
                staff = connection.execute(
                    "SELECT gender, staff_category FROM staff_members WHERE id=?",
                    (int(selection[0]),),
                ).fetchone()
                events = StaffService(connection).list_staff_events(staff["gender"]) if staff and staff["gender"] else []
            self.staff_event_options = {
                f'{row["event_code"]} · {row["event_name"]} · {row["gender_category"]}': row["id"]
                for row in events
            } if staff and staff["staff_category"] == "PARTICIPATING_FACULTY" else {}
            options = list(self.staff_event_options) or ["No assignable staff events"]
            self.event_menu.configure(values=options, state="normal" if self.staff_event_options else "disabled")
            self.event_var.set(options[0])
        except Exception as exc:
            messagebox.showerror("Staff events failed", str(exc), parent=self)

    def assign_selected(self):
        selection = self.table.selection()
        event_id = self.staff_event_options.get(self.event_var.get())
        if not selection or event_id is None:
            messagebox.showwarning("Select staff and event", "Select a participating faculty member and a staff event.", parent=self)
            return
        try:
            with get_connection() as connection:
                StaffService(connection).assign_event(
                    staff_id=int(selection[0]), staff_event_id=event_id,
                    competition_level=self.level_var.get(),
                )
            messagebox.showinfo("Staff event assigned", "Faculty member assigned to the staff event.", parent=self)
        except Exception as exc:
            messagebox.showerror("Staff event assignment failed", str(exc), parent=self)


class FeeSummaryWindow(WorkspaceWindow):
    """College-level fee estimate using the official IPSGM fee schedule."""

    def __init__(self, master):
        super().__init__(master)
        self.title("College Fee Summary")
        self.geometry("900x650")
        self.minsize(760, 500)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {
            f'{row["college_code"]} · {row["name"]}': row["id"] for row in self.colleges
        }
        self._build()

    def _build(self):
        ctk.CTkLabel(self, text="College Fee Summary", font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(self, text="Participant fees are counted once per participant per level; participating faculty are charged per event.").pack(anchor="w", padx=20, pady=(0, 12))
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 10))
        self.college_var = tk.StringVar(value=next(iter(self.college_options), ""))
        self.level_var = tk.StringVar(value="Regional")
        ctk.CTkOptionMenu(toolbar, values=list(self.college_options) or ["No colleges"], variable=self.college_var, width=360, state="normal" if self.college_options else "disabled").pack(side="left")
        ctk.CTkOptionMenu(toolbar, values=["Regional", "State"], variable=self.level_var, width=120).pack(side="left", padx=8)
        ctk.CTkButton(toolbar, text="Calculate", command=self.calculate, width=110).pack(side="left")
        ctk.CTkButton(toolbar, text="Record Payment", command=self.open_payment_dialog, width=135).pack(side="left", padx=8)
        self.output = ctk.CTkTextbox(self, wrap="word")
        self.output.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        ctk.CTkLabel(
            self,
            text="The PDF provides free, unfurnished accommodation on request; room occupancy is for logistics and adds no fee. Officiating honorarium is a host expense, not a college fee.",
            wraplength=840, text_color=("gray40", "gray70"),
        ).pack(anchor="w", padx=20, pady=(0, 16))

    def open_payment_dialog(self):
        college_id = self.college_options.get(self.college_var.get())
        if college_id is None:
            messagebox.showwarning("Select college", "Select a college first.", parent=self)
            return
        dialog = ctk.CTkToplevel(self)
        dialog.title("Record College Payment")
        dialog.geometry("440x430")
        dialog.transient(self)
        dialog.grab_set()
        ctk.CTkLabel(dialog, text="Record Fee Payment", font=ctk.CTkFont(size=21, weight="bold")).pack(anchor="w", padx=20, pady=(18, 12))
        charge_labels = {
            "Student participation fee": "STUDENT_" + self.level_var.get().upper(),
            "Participating faculty event fee": "FACULTY_EVENT",
            "Institution contribution (one-time)": "INSTITUTION_CONTRIBUTION",
        }
        charge_var = tk.StringVar(value=next(iter(charge_labels)))
        method_var = tk.StringVar(value="UPI")
        ctk.CTkLabel(dialog, text="Charge").pack(anchor="w", padx=20)
        ctk.CTkOptionMenu(dialog, values=list(charge_labels), variable=charge_var, width=390).pack(padx=20, pady=(3, 10))
        ctk.CTkLabel(dialog, text="Amount (₹)").pack(anchor="w", padx=20)
        amount_entry = ctk.CTkEntry(dialog, placeholder_text="e.g. 400.00", width=390)
        amount_entry.pack(padx=20, pady=(3, 10))
        ctk.CTkLabel(dialog, text="Payment method").pack(anchor="w", padx=20)
        ctk.CTkOptionMenu(dialog, values=["UPI", "CASH", "BANK_TRANSFER", "CHEQUE", "OTHER"], variable=method_var, width=390).pack(padx=20, pady=(3, 10))
        ctk.CTkLabel(dialog, text="Transaction / cheque reference (optional)").pack(anchor="w", padx=20)
        reference_entry = ctk.CTkEntry(dialog, placeholder_text="Reference number", width=390)
        reference_entry.pack(padx=20, pady=(3, 10))
        ctk.CTkLabel(dialog, text="Note (optional)").pack(anchor="w", padx=20)
        note_entry = ctk.CTkEntry(dialog, placeholder_text="Payment note", width=390)
        note_entry.pack(padx=20, pady=(3, 12))

        def save():
            try:
                charge_code = charge_labels[charge_var.get()]
                level_code = None if charge_code == "INSTITUTION_CONTRIBUTION" else self.level_var.get().upper()
                with get_connection() as connection:
                    receipt = PaymentService(connection).record_payment(
                        college_id=college_id, charge_code=charge_code,
                        level_code=level_code, amount=amount_entry.get(),
                        payment_method=method_var.get(),
                        reference_number=reference_entry.get(), notes=note_entry.get(),
                    )
                dialog.destroy()
                messagebox.showinfo(
                    "Payment recorded",
                    f'Receipt: {receipt["receipt_number"]}\\nAmount: ₹{receipt["amount"]:,.2f}',
                    parent=self,
                )
                self.calculate()
            except Exception as exc:
                messagebox.showerror("Payment not recorded", str(exc), parent=dialog)

        ctk.CTkButton(dialog, text="Save Payment & Generate Receipt", command=save, width=390).pack(padx=20, pady=(0, 18))

    def calculate(self):
        college_id = self.college_options.get(self.college_var.get())
        if college_id is None:
            messagebox.showwarning("Select college", "Select a college first.", parent=self)
            return
        try:
            with get_connection() as connection:
                result = FeeCalculationService(connection).calculate_college(
                    college_id=college_id, competition_level=self.level_var.get(),
                )
            self.output.delete("1.0", "end")
            self.output.insert("end", f'COLLEGE: {result["college_name"]}\n')
            self.output.insert("end", f'LEVEL: {result["competition_level"]}\n')
            self.output.insert("end", f'PARTICIPANTS: {result["participant_count"]}\n')
            self.output.insert("end", f'FACULTY EVENT ENTRIES: {result["faculty_event_count"]}\n\n')
            for line in result["lines"]:
                amount = "Needs input" if line["amount"] is None else f'₹{line["amount"]:,.2f}'
                self.output.insert("end", f'{line["description"]}: {amount}\n  {line["note"]}\n\n')
            self.output.insert("end", f'LEVEL DUES (excluding institution contribution): ₹{result["level_dues"]:,.2f}\n')
            if result["complete"]:
                self.output.insert("end", f'TOTAL IF THE ONE-TIME INSTITUTION CONTRIBUTION IS STILL UNPAID: ₹{result["total_college_dues"]:,.2f}\n')
            else:
                self.output.insert("end", "TOTAL ESTIMATE: Incomplete — enter total student strength in college details.\n")
            self.output.insert("end", f'\nHOST-PAID OFFICIATING HONORARIUM (separate): ₹{result["host_expense_total"]:,.2f}\n')
            with get_connection() as connection:
                ledger = PaymentService(connection).college_summary(
                    college_id=college_id, competition_level=self.level_var.get(),
                )
                history = ledger["payments"]
            self.output.insert("end", "\nPAYMENT LEDGER\n")
            for line in ledger["lines"]:
                self.output.insert(
                    "end",
                    f'{line["description"]}: Due ₹{line["due"]:,.2f} | Paid ₹{line["paid"]:,.2f} | Balance ₹{line["balance"]:,.2f}\n',
                )
            if not ledger["complete"]:
                self.output.insert("end", "Institution contribution balance unavailable until student strength is entered.\n")
            self.output.insert(
                "end",
                f'TOTAL DUE: ₹{ledger["total_due"]:,.2f} | TOTAL PAID: ₹{ledger["total_paid"]:,.2f} | OUTSTANDING: ₹{ledger["total_balance"]:,.2f}\n',
            )
            self.output.insert("end", "\nRECENT RECEIPTS\n")
            for payment in history[:20]:
                self.output.insert(
                    "end",
                    f'{payment["receipt_number"]} · {payment["paid_on"]} · {payment["charge_description"]} · ₹{payment["amount_paise"] / 100:,.2f} · {payment["payment_method"]}\n',
                )
            if not history:
                self.output.insert("end", "No payments recorded for this college and level.\n")
        except Exception as exc:
            messagebox.showerror("Fee calculation failed", str(exc), parent=self)


class PaymentManagementWindow(WorkspaceWindow):
    """Records college fee payments and displays balances and receipt history."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Fee Collection & Receipts")
        self.geometry("1180x760")
        self.minsize(820, 580)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {
            f'{row["college_code"]} · {row["name"]}': row["id"] for row in self.colleges
        }
        self.charge_options = {
            "Student participation fee": "STUDENT",
            "Participating faculty event fee": "FACULTY_EVENT",
            "Institution contribution (one-time)": "INSTITUTION_CONTRIBUTION",
        }
        self._build()
        self.refresh_summary()

    def _build(self):
        ctk.CTkLabel(
            self, text="Fee Collection & Receipts",
            font=ctk.CTkFont(size=24, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(
            self,
            text="Record actual collections against calculated dues. Partial payments are allowed; over-collection is rejected.",
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", padx=20, pady=(0, 12))

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 10))
        self.college_var = tk.StringVar(value=next(iter(self.college_options), ""))
        self.level_var = tk.StringVar(value="Regional")
        ctk.CTkOptionMenu(
            toolbar, values=list(self.college_options) or ["No colleges"],
            variable=self.college_var, width=380,
            state="normal" if self.college_options else "disabled",
            command=lambda _v: self.refresh_summary(),
        ).pack(side="left")
        ctk.CTkOptionMenu(
            toolbar, values=["Regional", "State"], variable=self.level_var,
            width=130, command=lambda _v: self.refresh_summary(),
        ).pack(side="left", padx=8)
        ctk.CTkButton(toolbar, text="Refresh", command=self.refresh_summary, width=100).pack(side="left")
        ctk.CTkButton(toolbar, text="Export Receipt History CSV", command=self.export_payment_history, width=190).pack(side="left", padx=8)

        form = ctk.CTkFrame(self)
        form.pack(fill="x", padx=20, pady=(0, 10))
        ctk.CTkLabel(form, text="Record payment", font=ctk.CTkFont(size=16, weight="bold")).grid(
            row=0, column=0, columnspan=6, padx=12, pady=(10, 4), sticky="w"
        )
        self.charge_var = tk.StringVar(value="Student participation fee")
        self.amount_entry = ctk.CTkEntry(form, placeholder_text="Amount (₹)", width=130)
        self.method_var = tk.StringVar(value="UPI")
        self.reference_entry = ctk.CTkEntry(form, placeholder_text="Transaction / cheque reference", width=230)
        self.notes_entry = ctk.CTkEntry(form, placeholder_text="Notes (optional)", width=190)
        ctk.CTkOptionMenu(
            form, values=list(self.charge_options), variable=self.charge_var,
            width=245, command=lambda _v: self.refresh_summary(),
        ).grid(row=1, column=0, padx=8, pady=10)
        self.amount_entry.grid(row=1, column=1, padx=8, pady=10)
        ctk.CTkOptionMenu(
            form, values=["CASH", "BANK_TRANSFER", "UPI", "CHEQUE", "OTHER"],
            variable=self.method_var, width=145,
        ).grid(row=1, column=2, padx=8, pady=10)
        self.reference_entry.grid(row=1, column=3, padx=8, pady=10)
        self.notes_entry.grid(row=1, column=4, padx=8, pady=10)
        ctk.CTkButton(form, text="Record & Generate Receipt", command=self.record_payment, width=190).grid(
            row=1, column=5, padx=8, pady=10
        )

        self.summary_label = ctk.CTkLabel(
            self, text="Select a college to view balances.",
            font=ctk.CTkFont(size=14, weight="bold"),
        )
        self.summary_label.pack(anchor="w", padx=22, pady=(4, 8))

        body = ctk.CTkFrame(self)
        body.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        ctk.CTkLabel(body, text="Charge balances", font=ctk.CTkFont(size=16, weight="bold")).pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        self.balance_table = ttk.Treeview(
            body, columns=("charge", "due", "paid", "balance"), show="headings", height=6
        )
        for key, label, width in (
            ("charge", "Charge", 360), ("due", "Due (₹)", 150),
            ("paid", "Paid (₹)", 150), ("balance", "Outstanding (₹)", 170),
        ):
            self.balance_table.heading(key, text=label)
            self.balance_table.column(key, width=width, minwidth=90, anchor="w" if key == "charge" else "e")
        self.balance_table.pack(fill="x", padx=10, pady=(0, 10))

        ctk.CTkLabel(body, text="Receipt history", font=ctk.CTkFont(size=16, weight="bold")).pack(
            anchor="w", padx=12, pady=(4, 4)
        )
        self.receipt_table = ttk.Treeview(
            body, columns=("receipt", "date", "charge", "method", "amount", "reference"),
            show="headings",
        )
        for key, label, width in (
            ("receipt", "Receipt number", 190), ("date", "Paid on", 100),
            ("charge", "Charge", 260), ("method", "Method", 120),
            ("amount", "Amount (₹)", 110), ("reference", "Reference", 180),
        ):
            self.receipt_table.heading(key, text=label)
            self.receipt_table.column(key, width=width, minwidth=75)
        self.receipt_table.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def _selected_college_id(self):
        return self.college_options.get(self.college_var.get())

    def refresh_summary(self):
        college_id = self._selected_college_id()
        if college_id is None:
            return
        try:
            with get_connection() as connection:
                service = PaymentService(connection)
                summary = service.college_summary(
                    college_id=college_id, competition_level=self.level_var.get()
                )
            self.balance_table.delete(*self.balance_table.get_children())
            for index, line in enumerate(summary["lines"]):
                self.balance_table.insert("", "end", iid=f"balance-{index}", values=(
                    line["description"], f'{line["due"]:,.2f}',
                    f'{line["paid"]:,.2f}', f'{line["balance"]:,.2f}',
                ))
            self.summary_label.configure(
                text=(
                    f'{summary["college_name"]} · {summary["competition_level"]}  |  '
                    f'Due ₹{summary["total_due"]:,.2f}  ·  '
                    f'Paid ₹{summary["total_paid"]:,.2f}  ·  '
                    f'Outstanding ₹{summary["total_balance"]:,.2f}'
                    if summary["complete"] else
                    f'{summary["college_name"]} · {summary["competition_level"]}  |  '
                    'Institution contribution requires total student strength.'
                )
            )
            self.receipt_table.delete(*self.receipt_table.get_children())
            for row in summary["payments"]:
                self.receipt_table.insert("", "end", iid=str(row["id"]), values=(
                    row["receipt_number"], row["paid_on"], row["charge_description"],
                    row["payment_method"], f'{row["amount_paise"] / 100:,.2f}',
                    row["reference_number"] or "",
                ))
        except Exception as exc:
            messagebox.showerror("Payment summary failed", str(exc), parent=self)

    def export_payment_history(self):
        college_id = self._selected_college_id()
        if college_id is None:
            messagebox.showwarning("Select college", "Select a college first.", parent=self)
            return
        destination = filedialog.asksaveasfilename(
            parent=self, title="Export payment history", defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            initialfile=f"ipsgm-payments-{self.level_var.get().lower()}.csv",
        )
        if not destination:
            return
        try:
            with get_connection() as connection:
                rows = PaymentService(connection).list_payments(
                    college_id=college_id, competition_level=self.level_var.get(),
                )
            with open(destination, "w", newline="", encoding="utf-8-sig") as handle:
                writer = csv.writer(handle)
                writer.writerow([
                    "Receipt Number", "College", "Charge", "Level",
                    "Amount (INR)", "Paid On", "Payment Method",
                    "Reference Number", "Notes",
                ])
                for row in rows:
                    writer.writerow([
                        row["receipt_number"], row["college_name"],
                        row["charge_description"], row["level_code"] or "ONE-TIME",
                        f"{row['amount_paise'] / 100:.2f}", row["paid_on"],
                        row["payment_method"], row["reference_number"] or "",
                        row["notes"] or "",
                    ])
            messagebox.showinfo(
                "Export complete",
                f"Exported {len(rows)} payment record(s) to:\n{destination}",
                parent=self,
            )
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)
    def record_payment(self):
        college_id = self._selected_college_id()
        if college_id is None:
            messagebox.showwarning("Select college", "Select a college first.", parent=self)
            return
        charge_label = self.charge_var.get()
        charge = self.charge_options.get(charge_label)
        if charge == "STUDENT":
            charge = f'STUDENT_{self.level_var.get().upper()}'
        try:
            with get_connection() as connection:
                receipt = PaymentService(connection).record_payment(
                    college_id=college_id,
                    charge_code=charge,
                    level_code=None if charge == "INSTITUTION_CONTRIBUTION" else self.level_var.get(),
                    amount=self.amount_entry.get(),
                    payment_method=self.method_var.get(),
                    reference_number=self.reference_entry.get(),
                    notes=self.notes_entry.get(),
                )
            self.amount_entry.delete(0, "end")
            self.reference_entry.delete(0, "end")
            self.notes_entry.delete(0, "end")
            self.refresh_summary()
            messagebox.showinfo(
                "Payment recorded",
                f'Payment saved successfully.\n\nReceipt: {receipt["receipt_number"]}\n'
                f'Amount: ₹{receipt["amount"]:,.2f}\nDate: {receipt["paid_on"]}',
                parent=self,
            )
        except Exception as exc:
            messagebox.showerror("Payment not recorded", str(exc), parent=self)


class RoomManagementWindow(WorkspaceWindow):
    """Maintains host rooms and allocates room capacity to participating colleges."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Accommodation & Room Allocation")
        self.geometry("1180x720")
        self.minsize(760, 500)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {
            f'{row["college_code"]} · {row["name"]}': row["id"] for row in self.colleges
        }
        self.room_options = {}
        self._build()
        self.refresh_rooms_and_allocations()

    def _build(self):
        ctk.CTkLabel(self, text="Accommodation & Room Allocation", font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(self, text="Rooms belong to the host college. Allocate a bed capacity in each room to a participating college; do not assign rooms directly to individual students.").pack(anchor="w", padx=20, pady=(0, 12))

        room_form = ctk.CTkFrame(self)
        room_form.pack(fill="x", padx=20, pady=(0, 8))
        ctk.CTkLabel(room_form, text="Create host room", font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, padx=8, pady=6, sticky="w")
        self.host_var = tk.StringVar(value=next(iter(self.college_options), ""))
        self.room_number_entry = ctk.CTkEntry(room_form, placeholder_text="Room number", width=160)
        self.room_capacity_entry = ctk.CTkEntry(room_form, placeholder_text="Capacity", width=120)
        ctk.CTkOptionMenu(room_form, values=list(self.college_options) or ["No colleges"], variable=self.host_var, width=260, state="normal" if self.college_options else "disabled").grid(row=1, column=0, padx=8, pady=8)
        self.room_number_entry.grid(row=1, column=1, padx=8, pady=8)
        self.room_capacity_entry.grid(row=1, column=2, padx=8, pady=8)
        ctk.CTkButton(room_form, text="Add Room", command=self.add_room, width=110).grid(row=1, column=3, padx=8, pady=8)

        allocation_form = ctk.CTkFrame(self)
        allocation_form.pack(fill="x", padx=20, pady=(0, 10))
        ctk.CTkLabel(allocation_form, text="Allocate room capacity to a participating college", font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, columnspan=5, padx=8, pady=6, sticky="w")
        self.room_var = tk.StringVar(value="No rooms")
        self.participant_college_var = tk.StringVar(value=next(iter(self.college_options), ""))
        self.level_var = tk.StringVar(value="Regional")
        self.beds_entry = ctk.CTkEntry(allocation_form, placeholder_text="Beds allocated", width=120)
        self.room_menu = ctk.CTkOptionMenu(allocation_form, values=["No rooms"], variable=self.room_var, width=250)
        self.room_menu.grid(row=1, column=0, padx=8, pady=8)
        ctk.CTkOptionMenu(allocation_form, values=list(self.college_options) or ["No colleges"], variable=self.participant_college_var, width=260, state="normal" if self.college_options else "disabled").grid(row=1, column=1, padx=8, pady=8)
        ctk.CTkOptionMenu(allocation_form, values=["Regional", "State"], variable=self.level_var, width=120).grid(row=1, column=2, padx=8, pady=8)
        self.beds_entry.grid(row=1, column=3, padx=8, pady=8)
        ctk.CTkButton(allocation_form, text="Allocate Beds", command=self.allocate_beds, width=130).grid(row=1, column=4, padx=8, pady=8)

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 8))
        self.occupied_entry = ctk.CTkEntry(toolbar, placeholder_text="Occupied beds", width=130)
        self.occupied_entry.pack(side="left")
        ctk.CTkButton(toolbar, text="Update Occupancy", command=self.update_occupancy, width=150).pack(side="left", padx=8)
        ctk.CTkButton(toolbar, text="Refresh", command=self.refresh_rooms_and_allocations, width=90).pack(side="left")
        self.count_label = ctk.CTkLabel(toolbar, text="0 allocations")
        self.count_label.pack(side="right")

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        columns = ("room", "host", "college", "level", "allocated", "occupied", "capacity")
        self.table = ttk.Treeview(frame, columns=columns, show="headings")
        for key, label, width in (
            ("room", "Room", 100), ("host", "Host college", 180),
            ("college", "Allocated to college", 220), ("level", "Level", 90),
            ("allocated", "Beds allocated", 100), ("occupied", "Occupied", 90),
            ("capacity", "Room capacity", 100),
        ):
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)

    def add_room(self):
        host_id = self.college_options.get(self.host_var.get())
        try:
            capacity = int(self.room_capacity_entry.get())
            with get_connection() as connection:
                RoomAllocationService(connection).create_room(
                    host_college_id=host_id, room_number=self.room_number_entry.get(),
                    capacity=capacity,
                )
            self.room_number_entry.delete(0, "end")
            self.room_capacity_entry.delete(0, "end")
            self.refresh_rooms_and_allocations()
        except Exception as exc:
            messagebox.showerror("Room creation failed", str(exc), parent=self)

    def refresh_rooms_and_allocations(self):
        try:
            with get_connection() as connection:
                rooms = connection.execute(
                    """SELECT r.*, c.college_code, c.name AS host_name
                       FROM accommodation_rooms r JOIN colleges c ON c.id=r.host_college_id
                       WHERE r.is_active=1 ORDER BY r.room_number"""
                ).fetchall()
                allocations = RoomAllocationService(connection).list_allocations()
            self.room_options = {
                f'{row["room_number"]} · {row["host_name"]} · capacity {row["capacity"]}': row["id"]
                for row in rooms
            }
            options = list(self.room_options) or ["No rooms"]
            self.room_menu.configure(values=options, state="normal" if self.room_options else "disabled")
            self.room_var.set(options[0])
            self.table.delete(*self.table.get_children())
            for row in allocations:
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["room_number"], row["host_college"], row["participant_college"],
                    row["competition_level"], row["allocated_beds"], row["occupied_beds"],
                    row["capacity"],
                ))
            self.count_label.configure(text=f"{len(allocations)} allocations")
        except Exception as exc:
            messagebox.showerror("Room list failed", str(exc), parent=self)

    def allocate_beds(self):
        room_id = self.room_options.get(self.room_var.get())
        college_id = self.college_options.get(self.participant_college_var.get())
        if room_id is None or college_id is None:
            messagebox.showwarning("Select room and college", "Select a room and participating college.", parent=self)
            return
        try:
            with get_connection() as connection:
                RoomAllocationService(connection).allocate_room(
                    room_id=room_id, participant_college_id=college_id,
                    competition_level=self.level_var.get(),
                    allocated_beds=int(self.beds_entry.get()),
                )
            self.beds_entry.delete(0, "end")
            self.refresh_rooms_and_allocations()
        except Exception as exc:
            messagebox.showerror("Room allocation failed", str(exc), parent=self)

    def update_occupancy(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select allocation", "Select a room allocation first.", parent=self)
            return
        try:
            with get_connection() as connection:
                RoomAllocationService(connection).set_occupancy(
                    int(selection[0]), int(self.occupied_entry.get())
                )
            self.occupied_entry.delete(0, "end")
            self.refresh_rooms_and_allocations()
        except Exception as exc:
            messagebox.showerror("Occupancy update failed", str(exc), parent=self)


class EventResultsWindow(WorkspaceWindow):
    """Enter a placing for selected participant(s), storing one award per student."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Add Points & Enter Results")
        self.geometry("1320x820")
        self.minsize(760, 500)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {"All colleges": None}
        self.college_options.update({
            f'{row["college_code"]} · {row["name"]}': row["id"] for row in self.colleges
        })
        with get_connection() as connection:
            self.events = EventService(connection).list_events()
        self.event_options = {
            f'{row["event_name"]} · {row["gender_category"]}': row["id"]
            for row in self.events
        }
        self._build()
        self.refresh_participants()
        self.refresh_results()

    def _build(self):
        ctk.CTkLabel(self, text="Add Points & Enter Results", font=ctk.CTkFont(size=25, weight="bold")).pack(anchor="w", padx=22, pady=(18, 2))
        ctk.CTkLabel(self, text="Select the event, choose participants, choose the finishing place and save. Points are calculated automatically.", text_color=("gray35", "gray70")).pack(anchor="w", padx=22, pady=(0, 14))

        filters = ctk.CTkFrame(self)
        filters.pack(fill="x", padx=20, pady=(0, 12))
        self.level_var = tk.StringVar(value="Regional")
        self.college_var = tk.StringVar(value="All colleges")
        self.event_var = tk.StringVar(value=next(iter(self.event_options), "No events"))
        ctk.CTkLabel(filters, text="Competition level").grid(row=0, column=0, padx=10, pady=(10, 2), sticky="w")
        ctk.CTkLabel(filters, text="College filter").grid(row=0, column=1, padx=10, pady=(10, 2), sticky="w")
        ctk.CTkLabel(filters, text="Event").grid(row=0, column=2, padx=10, pady=(10, 2), sticky="w")
        ctk.CTkOptionMenu(filters, values=["Regional", "State"], variable=self.level_var, width=130, command=lambda _v: (self.refresh_participants(), self.refresh_results())).grid(row=1, column=0, padx=10, pady=(0, 10), sticky="w")
        ctk.CTkOptionMenu(filters, values=list(self.college_options) or ["No colleges"], variable=self.college_var, width=300, command=lambda _v: self.refresh_participants()).grid(row=1, column=1, padx=10, pady=(0, 10), sticky="w")
        ctk.CTkOptionMenu(filters, values=list(self.event_options) or ["No events"], variable=self.event_var, width=300, command=lambda _v: (self.refresh_participants(), self.refresh_results())).grid(row=1, column=2, padx=10, pady=(0, 10), sticky="w")
        self.championship_var = tk.StringVar(value="Overall")
        ctk.CTkLabel(filters, text="Standings").grid(row=0, column=3, padx=10, pady=(10, 2), sticky="w")
        ctk.CTkOptionMenu(
            filters,
            values=["Overall", "Boys Sports", "Girls Sports", "Games"],
            variable=self.championship_var, width=210,
            command=lambda _v: self.refresh_results(),
        ).grid(row=1, column=3, padx=10, pady=(0, 10))
        ctk.CTkButton(filters, text="Refresh", command=lambda: (self.refresh_participants(), self.refresh_results()), width=90).grid(row=1, column=4, padx=10, pady=(0, 10))

        entry = ctk.CTkFrame(self)
        entry.pack(fill="x", padx=20, pady=(0, 12))
        ctk.CTkLabel(entry, text="1. Select participant(s)", font=ctk.CTkFont(size=16, weight="bold")).pack(anchor="w", padx=14, pady=(10, 2))
        ctk.CTkLabel(entry, text="For a team or relay, select every roster member who shares the placing. Each student is saved separately.", text_color=("gray40", "gray70")).pack(anchor="w", padx=14, pady=(0, 8))
        self.participant_table = ttk.Treeview(entry, columns=("chest", "pin", "name", "existing"), show="headings", selectmode="extended", height=7)
        for key, label, width in (
            ("chest", "Chest number", 150), ("pin", "PIN number", 160),
            ("name", "Participant", 260), ("existing", "Current result", 160),
        ):
            self.participant_table.heading(key, text=label)
            self.participant_table.column(key, width=width, minwidth=90)
        self.participant_table.pack(fill="x", padx=12, pady=(0, 10))

        controls = ctk.CTkFrame(entry, fg_color="transparent")
        controls.pack(fill="x", padx=12, pady=(0, 12))
        self.place_var = tk.StringVar(value="1")
        ctk.CTkLabel(controls, text="2. Finishing place").pack(side="left", padx=(0, 6))
        ctk.CTkOptionMenu(controls, values=["1", "2", "3", "4"], variable=self.place_var, width=85).pack(side="left")
        self.tied_var = tk.BooleanVar(value=False)
        self.tied_check = ctk.CTkCheckBox(controls, text="Fourth place is tied (Sports only)", variable=self.tied_var)
        self.tied_check.pack(side="left", padx=12)
        self.note_entry = ctk.CTkEntry(controls, placeholder_text="Optional result note", width=240)
        self.note_entry.pack(side="left", padx=8)
        ctk.CTkButton(controls, text="3. Save Points", command=self.save_result, width=230).pack(side="right")

        lower = ctk.CTkFrame(self, fg_color="transparent")
        lower.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        result_panel = ctk.CTkFrame(lower)
        result_panel.pack(side="left", fill="both", expand=True, padx=(0, 8))
        ctk.CTkLabel(result_panel, text="Individual event awards", font=ctk.CTkFont(size=17, weight="bold")).pack(anchor="w", padx=12, pady=(10, 4))
        self.results_table = ttk.Treeview(result_panel, columns=("student", "pin", "college", "event", "place", "points"), show="headings", height=10)
        for key, label, width in (
            ("student", "Student", 180), ("pin", "PIN", 125), ("college", "College", 190),
            ("event", "Event", 150), ("place", "Place", 65), ("points", "Points", 65),
        ):
            self.results_table.heading(key, text=label)
            self.results_table.column(key, width=width, minwidth=55)
        self.results_table.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        standings_panel = ctk.CTkFrame(lower, width=310)
        standings_panel.pack(side="right", fill="y")
        ctk.CTkLabel(standings_panel, text="College championship", font=ctk.CTkFont(size=17, weight="bold")).pack(anchor="w", padx=12, pady=(10, 4))
        self.standings = ttk.Treeview(standings_panel, columns=("college", "awards", "points"), show="headings", height=10)
        for key, label, width in (("college", "College", 180), ("awards", "Awards", 65), ("points", "Points", 65)):
            self.standings.heading(key, text=label)
            self.standings.column(key, width=width, minwidth=55)
        self.standings.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def refresh_participants(self):
        event_id = self.event_options.get(self.event_var.get())
        college_id = self.college_options.get(self.college_var.get())
        if event_id is None:
            return
        try:
            with get_connection() as connection:
                level_id = connection.execute(
                    "SELECT id FROM competition_levels WHERE code=?",
                    (self.level_var.get().upper(),),
                ).fetchone()["id"]
                rows = connection.execute(
                    """SELECT a.id, a.chest_number, s.pin_number, s.participant_name,
                              rr.place, rr.tied, e.sport_type
                       FROM event_assignments a
                       JOIN students s ON s.id=a.student_id
                       JOIN events e ON e.id=a.event_id
                       LEFT JOIN event_result_entries rr ON rr.assignment_id=a.id
                       WHERE a.event_id=? AND a.competition_level_id=?
                         AND (? IS NULL OR s.college_id=?) AND a.is_active=1 AND s.is_active=1
                       ORDER BY s.participant_name COLLATE NOCASE""",
                    (event_id, level_id, college_id, college_id),
                ).fetchall()
            self.participant_table.delete(*self.participant_table.get_children())
            for row in rows:
                current = f'{row["place"]} place' if row["place"] else "Not entered"
                self.participant_table.insert("", "end", iid=str(row["id"]), values=(
                    row["chest_number"] or "", row["pin_number"], row["participant_name"], current,
                ))
        except Exception as exc:
            messagebox.showerror("Participant list failed", str(exc), parent=self)

    def save_result(self):
        assignment_ids = [int(item) for item in self.participant_table.selection()]
        if not assignment_ids:
            messagebox.showwarning("Select participants", "Select at least one assigned participant.", parent=self)
            return
        try:
            with get_connection() as connection:
                service = EventPointsService(connection)
                service.record_results(
                    assignment_ids=assignment_ids,
                    place=int(self.place_var.get()),
                    tied=self.tied_var.get(),
                    result_note=self.note_entry.get() or None,
                )
            messagebox.showinfo(
                "Results saved",
                f"Saved an individual result for each of {len(assignment_ids)} selected participant(s).",
                parent=self,
            )
            self.refresh_participants()
            self.refresh_results()
        except Exception as exc:
            messagebox.showerror("Result save failed", str(exc), parent=self)

    def refresh_results(self):
        try:
            event_id = self.event_options.get(self.event_var.get())
            with get_connection() as connection:
                service = EventPointsService(connection)
                rows = service.list_event_results(
                    competition_level=self.level_var.get(), event_id=event_id
                )
                category = self.championship_var.get()
                sport_type = "games" if category.endswith("Games") else "athletics" if "Sports" in category else None
                gender = "Male" if category.startswith("Boys") else "Female" if category.startswith("Girls") else None
                event_group = None
                standings = service.college_standings(
                    competition_level=self.level_var.get(),
                    sport_type=sport_type,
                    gender_category=gender,
                    event_group=event_group,
                )
            self.results_table.delete(*self.results_table.get_children())
            for row in rows:
                self.results_table.insert("", "end", iid=str(row["id"]), values=(
                    row["participant_name"], row["pin_number"],
                    f'{row["college_code"]} · {row["college_name"]}',
                    row["event_name"], f'{row["place"]}{" (T)" if row["tied"] else ""}',
                    row["points"],
                ))
            self.standings.delete(*self.standings.get_children())
            previous_points = None
            rank = 0
            for index, row in enumerate(standings, start=1):
                if row["total_points"] != previous_points:
                    rank = index
                    previous_points = row["total_points"]
                self.standings.insert("", "end", iid=str(row["college_id"]), values=(
                    f'{rank}. {row["college_name"]}', row["student_event_awards"], row["total_points"],
                ))
        except Exception as exc:
            messagebox.showerror("Results refresh failed", str(exc), parent=self)


class EventPreferenceReviewWindow(WorkspaceWindow):
    """Reviews event choices extracted from college workbooks."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Imported Event Choices")
        self.geometry("1160x650")
        self.minsize(760, 500)
        with get_connection() as connection:
            self.events = EventService(connection).list_events()
        self.event_options = {
            f'{row["event_code"]} · {row["event_name"]} · {row["gender_category"]}': row["id"]
            for row in self.events
        }
        self._build()
        self.refresh_preferences()

    def _build(self):
        ctk.CTkLabel(self, text="Imported Event Choices", font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(self, text="These are event names supplied by colleges in their workbooks. Unmatched names stay visible until the operator links them to an official event.").pack(anchor="w", padx=20, pady=(0, 12))
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 8))
        self.status_var = tk.StringVar(value="All")
        ctk.CTkOptionMenu(toolbar, values=["All", "UNMATCHED", "MATCHED", "ASSIGNED"], variable=self.status_var, command=lambda _v: self.refresh_preferences(), width=140).pack(side="left")
        self.event_var = tk.StringVar(value=next(iter(self.event_options), "No events"))
        ctk.CTkOptionMenu(toolbar, values=list(self.event_options) or ["No events"], variable=self.event_var, width=360).pack(side="left", padx=8)
        ctk.CTkButton(toolbar, text="Link Selected Choice", command=self.resolve_selected, width=160).pack(side="left", padx=4)
        ctk.CTkButton(toolbar, text="Refresh", command=self.refresh_preferences, width=90).pack(side="left", padx=4)
        self.count_label = ctk.CTkLabel(toolbar, text="0 choices")
        self.count_label.pack(side="right")

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        columns = ("pin", "participant", "gender", "requested", "matched", "status")
        self.table = ttk.Treeview(frame, columns=columns, show="headings")
        for key, label, width in (
            ("pin", "PIN", 145), ("participant", "Participant", 190),
            ("gender", "Gender", 80), ("requested", "College event name", 230),
            ("matched", "Official event", 260), ("status", "Status", 100),
        ):
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)

    def refresh_preferences(self):
        status = None if self.status_var.get() == "All" else self.status_var.get()
        try:
            with get_connection() as connection:
                rows = ParticipantImportService(connection).list_event_preferences(match_status=status)
            self.table.delete(*self.table.get_children())
            for row in rows:
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["pin_number"], row["participant_name"], row["gender"] or "",
                    row["source_event_name"],
                    f'{row["event_code"]} · {row["event_name"]}' if row["event_id"] else "—",
                    row["match_status"],
                ))
            self.count_label.configure(text=f"{len(rows)} choices")
        except Exception as exc:
            messagebox.showerror("Event choices failed", str(exc), parent=self)

    def resolve_selected(self):
        selection = self.table.selection()
        event_id = self.event_options.get(self.event_var.get())
        if not selection or event_id is None:
            messagebox.showwarning("Select a choice", "Select an imported event choice and an official event.", parent=self)
            return
        try:
            with get_connection() as connection:
                ParticipantImportService(connection).resolve_event_preference(
                    int(selection[0]), event_id
                )
            self.refresh_preferences()
        except Exception as exc:
            messagebox.showerror("Event choice mapping failed", str(exc), parent=self)
