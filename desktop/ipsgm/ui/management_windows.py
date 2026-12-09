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
from ipsgm.ui.window_utils import fit_window



def _add_horizontal_scrollbar(tree, parent):
    """Add horizontal scrolling without changing the existing vertical scrollbar."""
    try:
        original_pack = tree.pack_info()
        tree.pack_forget()
        horizontal = ttk.Scrollbar(parent, orient="horizontal", command=tree.xview)
        tree.configure(xscrollcommand=horizontal.set)
        horizontal.pack(side="bottom", fill="x", padx=8, pady=(0, 6))
        tree.pack(**original_pack)
    except tk.TclError:
        pass


class WorkspaceWindow(ctk.CTkToplevel):
    """Single-workspace navigation: hide the dashboard and restore it on Back/close."""

    def __init__(self, master):
        super().__init__(master)
        self._dashboard = master
        master.withdraw()
        self.configure(fg_color=("#F4F6FA", "#111827"))
        self.protocol("WM_DELETE_WINDOW", self.go_back)
        # Add missing scrollbars to every Treeview after each workspace builds.
        self.after_idle(self._ensure_all_table_scrollbars)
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

    def _ensure_all_table_scrollbars(self):
        """Ensure every table has both vertical and horizontal scrolling."""
        def visit(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Treeview):
                    try:
                        pack_options = child.pack_info()
                        if not child.cget("yscrollcommand"):
                            vertical = ttk.Scrollbar(child.master, orient="vertical", command=child.yview)
                            child.configure(yscrollcommand=vertical.set)
                            vertical.pack(side="right", fill="y", padx=(0, 6), pady=6)
                        if not child.cget("xscrollcommand"):
                            child.pack_forget()
                            horizontal = ttk.Scrollbar(child.master, orient="horizontal", command=child.xview)
                            child.configure(xscrollcommand=horizontal.set)
                            horizontal.pack(side="bottom", fill="x", padx=6, pady=(0, 6))
                            child.pack(**pack_options)
                    except (tk.TclError, KeyError):
                        pass
                visit(child)
        if self.winfo_exists():
            visit(self)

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
        fit_window(self, 1280, 860, 900, 600)
        self.college_service = CollegeService()
        self.colleges = self.college_service.list_colleges()
        self.college_lookup = {f"{row['college_code']} · {row['name']}": row["id"] for row in self.colleges}
        self.student_filter_var = tk.StringVar(value="All Colleges")
        self.event_lookup = {}
        self.selected_student_id = None
        self._build()
        self.refresh_students()

    def _build(self):
        ctk.CTkLabel(self, text="Participant Management", font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 3))
        ctk.CTkLabel(self, text="Manage participant records imported from college workbooks.").pack(anchor="w", padx=20, pady=(0, 12))

        # The participant editor has several fields; keep it horizontally
        # scrollable on compact displays instead of letting controls overlap.
        form = ctk.CTkScrollableFrame(
            self, orientation="horizontal", height=82)
        form.pack(fill="x", padx=20, pady=(0, 12))
        self.pin_entry = ctk.CTkEntry(form, placeholder_text="PIN number")
        self.name_entry = ctk.CTkEntry(form, placeholder_text="Participant name")
        self.dob_entry = ctk.CTkEntry(form, placeholder_text="DOB (YYYY-MM-DD)")
        self.branch_entry = ctk.CTkEntry(form, placeholder_text="Year / Branch")
        self.mobile_entry = ctk.CTkEntry(form, placeholder_text="Mobile")
        self.gender_var = tk.StringVar(value="Male")

        for col, widget in enumerate((self.pin_entry, self.name_entry, self.dob_entry, self.branch_entry, self.mobile_entry), start=0):
            widget.grid(row=1, column=col, padx=8, pady=8, sticky="ew")
        ctk.CTkOptionMenu(form, values=["Male", "Female", "Other"], variable=self.gender_var, width=110).grid(row=1, column=5, padx=8, pady=8, sticky="ew")
        for col in range(6):
            form.grid_columnconfigure(col, weight=1)

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=20, pady=(0, 5))
        self.save_button = ctk.CTkButton(actions, text="Add Student", command=self.save_student, state="normal", width=140)
        self.save_button.pack(side="left", padx=(0, 8))
        self.approve_button = ctk.CTkButton(actions, text="Approve Selected", command=self.approve_selected, fg_color="#237A4B", width=150, state="disabled")
        self.approve_button.pack(side="left", padx=4)
        self.reject_button = ctk.CTkButton(actions, text="Reject Selected", command=self.reject_selected, fg_color="#A66A22", width=165)
        self.reject_button.pack(side="left", padx=4)
        ctk.CTkButton(actions, text="Select All", command=self.select_all_students, width=105).pack(side="left", padx=4)
        ctk.CTkButton(actions, text="Delete Selected", command=self.delete_selected_students, fg_color="#A33B3B", width=145).pack(side="left", padx=4)
        ctk.CTkButton(actions, text="Clear Form", command=self.clear_form, fg_color="gray", width=120).pack(side="left", padx=4)

        toolbar = ctk.CTkScrollableFrame(
            self, orientation="horizontal", height=46,
            fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 5))
        self.search_entry = ctk.CTkEntry(toolbar, placeholder_text="Search PIN or participant name", width=320)
        self.search_entry.pack(side="left")
        self.search_entry.bind("<KeyRelease>", lambda _event: self.refresh_students())
        ctk.CTkOptionMenu(toolbar, values=["All Colleges", *self.college_lookup.keys()], variable=self.student_filter_var, command=lambda _value: self.refresh_students(), width=250).pack(side="left", padx=6)
        self.level_var = tk.StringVar(value="Regional")
        ctk.CTkOptionMenu(toolbar, values=["Regional", "State"], variable=self.level_var, width=120).pack(side="left", padx=8)
        ctk.CTkButton(toolbar, text="Check Eligibility", command=self.check_eligibility, width=145).pack(side="left", padx=4)
        ctk.CTkButton(toolbar, text="Process Imported Choices (Bulk)", command=self.bulk_assign_imported_choices, width=220).pack(side="left", padx=4)
        self.count_label = ctk.CTkLabel(toolbar, text="0 participants")
        self.count_label.pack(side="right")

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 10))
        columns = ("pin", "name", "college", "gender", "dob", "branch", "mobile", "sports", "games", "approval")
        self.table = ttk.Treeview(frame, columns=columns, show="headings", selectmode="extended")
        headings = {"pin": ("PIN", 150), "name": ("Participant", 220), "college": ("College", 260), "gender": ("Gender", 90), "dob": ("Date of birth", 120), "branch": ("Year / Branch", 130), "mobile": ("Mobile", 120), "sports": ("Sports", 200), "games": ("Games", 200), "approval": ("Approval", 110)}
        for key, (label, width) in headings.items():
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        _add_horizontal_scrollbar(self.table, frame)
        self.table.bind("<<TreeviewSelect>>", self.on_student_selected)

    def _bool_value(self, value):
        return True if value == "Yes" else False if value == "No" else None

    def save_student(self):
        try:
            payload = {
                "participant_name": self.name_entry.get(),
                "gender": self.gender_var.get(),
                "date_of_birth": self.dob_entry.get(),
                "year_or_branch": self.branch_entry.get(),
                "mobile": self.mobile_entry.get(),
            }
            with get_connection() as connection:
                service = StudentService(connection)
                if self.selected_student_id is None:
                    college_id = self.college_lookup.get(self.student_filter_var.get())
                    if college_id is None:
                        raise ValueError("Choose a college in the list filter before adding a student.")
                    payload.update({"college_id": college_id, "pin_number": self.pin_entry.get()})
                    service.create_student(payload)
                    message = "Student record created."
                else:
                    service.update_student(self.selected_student_id, payload)
                    message = "Student record updated."
            self.clear_form()
            self.refresh_students()
            messagebox.showinfo("Student saved", message, parent=self)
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
            self.save_button.configure(text="Update Student", state="normal")
            self.approve_button.configure(state="normal")
        except Exception as exc:
            messagebox.showerror("Participant load failed", str(exc), parent=self)

    def select_all_students(self):
        self.table.selection_set(self.table.get_children())

    def approve_selected(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select students", "Select one or more students first.", parent=self)
            return
        try:
            with get_connection() as connection:
                pending = []
                for item in selection:
                    row = StudentRepository(connection).get(int(item))
                    if row is not None and row["is_active"] and row["approval_status"] != "APPROVED":
                        pending.append(row)
                if not pending:
                    messagebox.showinfo("Nothing to approve", "None of the selected students are pending approval.", parent=self)
                    return
                if not messagebox.askyesno(
                    "Confirm student approval",
                    f"Approve {len(pending)} pending student(s)? Check their details before confirming.",
                    parent=self,
                ):
                    return
                service = StudentService(connection)
                approved = 0
                blocked = []
                for row in pending:
                    try:
                        service.approve_student(int(row["id"]), self.level_var.get())
                        approved += 1
                    except ValueError as exc:
                        blocked.append(f"{row['pin_number']}: {exc}")
            self.refresh_students()
            summary = f"Approved {approved} student(s)."
            if blocked:
                summary += f"\nBlocked {len(blocked)} ineligible student(s):\n" + "\n".join(blocked[:10])
                if len(blocked) > 10:
                    summary += f"\n…and {len(blocked) - 10} more."
            messagebox.showinfo("Approval complete", summary, parent=self)
        except Exception as exc:
            messagebox.showerror("Approval failed", str(exc), parent=self)

    def reject_selected(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select students", "Select one or more students first.", parent=self)
            return
        try:
            with get_connection() as connection:
                pending = [
                    row for item in selection
                    if (row := StudentRepository(connection).get(int(item))) is not None
                    and row["is_active"] and row["approval_status"] != "REJECTED"
                ]
                if not pending:
                    messagebox.showinfo("Nothing to reject", "None of the selected students are pending approval.", parent=self)
                    return
                if not messagebox.askyesno(
                    "Confirm rejection",
                    f"Reject {len(pending)} selected student(s), including already-approved students?",
                    parent=self,
                ):
                    return
                service = StudentService(connection)
                rejected = sum(1 for row in pending if service.reject_student(int(row["id"])))
            self.refresh_students()
            messagebox.showinfo("Rejection complete", f"Marked {rejected} student(s) as not approved.", parent=self)
        except Exception as exc:
            messagebox.showerror("Student rejection failed", str(exc), parent=self)

    def delete_selected_students(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select students", "Select one or more students first.", parent=self)
            return
        count = len(selection)
        if not messagebox.askyesno(
            "Permanently delete students",
            f"Permanently delete {count} selected student record(s) and their linked event choices, "
            "assignments and eligibility history? This cannot be undone.",
            icon="warning",
            parent=self,
        ):
            return
        try:
            with get_connection() as connection:
                service = StudentService(connection)
                deleted = sum(1 for item in selection if service.delete_student(int(item)))
            self.clear_form()
            self.refresh_students()
            messagebox.showinfo("Students deleted", f"Deleted {deleted} student record(s).", parent=self)
        except Exception as exc:
            messagebox.showerror("Student deletion failed", str(exc), parent=self)

    def clear_form(self):
        self.selected_student_id = None
        self.pin_entry.configure(state="normal")
        self.save_button.configure(text="Add Student", state="normal")
        self.approve_button.configure(state="disabled")
        for entry in (self.pin_entry, self.name_entry, self.dob_entry, self.branch_entry, self.mobile_entry):
            entry.delete(0, "end")
        for item in self.table.selection():
            self.table.selection_remove(item)

    def refresh_students(self):
        if not hasattr(self, "table"):
            return
        try:
            with get_connection() as connection:
                college_id = self.college_lookup.get(self.student_filter_var.get()) if self.student_filter_var.get() != "All Colleges" else None
                rows = StudentRepository(connection).list(college_id=college_id, search=self.search_entry.get())
                assignments = connection.execute(
                    """SELECT a.student_id, e.event_name, e.sport_type, cl.code AS level_code
                       FROM event_assignments a JOIN events e ON e.id=a.event_id
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       WHERE a.is_active=1 ORDER BY e.event_name"""
                ).fetchall()
                event_labels = {}
                for assignment in assignments:
                    bucket = "sports" if str(assignment["sport_type"]).casefold() == "athletics" else "games"
                    event_labels.setdefault(int(assignment["student_id"]), {"sports": [], "games": []})[bucket].append(
                        f'{assignment["event_name"]} ({assignment["level_code"]})')
                preferences = connection.execute(
                    """SELECT p.student_id, p.source_event_name, p.match_status,
                              e.event_name, e.sport_type
                       FROM participant_event_preferences p
                       LEFT JOIN events e ON e.id=p.event_id
                       ORDER BY p.source_event_name"""
                ).fetchall()
                for preference in preferences:
                    sid = int(preference["student_id"])
                    bucket = "sports" if str(preference["source_event_name"]).casefold().startswith("sports:") else "games" if str(preference["source_event_name"]).casefold().startswith("games:") else ("sports" if str(preference["sport_type"]).casefold() == "athletics" else "games")
                    label = preference["event_name"] or preference["source_event_name"].split(":", 1)[-1].strip()
                    if preference["match_status"] == "UNMATCHED":
                        label += " [UNMATCHED]"
                    target = event_labels.setdefault(sid, {"sports": [], "games": []})[bucket]
                    if label and label not in target:
                        target.append(label)
            self.table.delete(*self.table.get_children())
            for row in rows:
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["pin_number"], row["participant_name"], row["college_name"],
                    row["gender"] or "", row["date_of_birth"] or "",
                    row["year_or_branch"] or "", row["mobile"] or "",
                    ", ".join(event_labels.get(int(row["id"]), {}).get("sports", [])) or "—",
                    ", ".join(event_labels.get(int(row["id"]), {}).get("games", [])) or "—",
                    row["approval_status"],
                ))
            self.count_label.configure(text=f"{len(rows)} participants")

        except Exception as exc:
            messagebox.showerror("Database error", str(exc), parent=self)

    def bulk_assign_imported_choices(self):
        student_ids = [int(item) for item in self.table.get_children()]
        if not student_ids:
            messagebox.showinfo("No participants", "There are no visible participants to process.", parent=self)
            return
        if not messagebox.askyesno(
            "Process imported event choices",
            f"Match and assign all eligible imported Sports/Games choices for {len(student_ids)} visible participant(s)?\n\nExisting assignments are kept. Invalid, unmatched, duplicate, or over-limit entries will be reported.",
            parent=self,
        ):
            return
        assigned = 0
        skipped = []
        try:
            with get_connection() as connection:
                importer = ParticipantImportService(connection)
                assigner = ParticipantAssignmentService(connection)
                for student_id in student_ids:
                    choices = importer.list_event_preferences(student_id=student_id, match_status="MATCHED")
                    for choice in choices:
                        event_id = choice["event_id"]
                        if event_id is None:
                            skipped.append(f'{choice["pin_number"]}: {choice["source_event_name"]} — unmatched')
                            continue
                        try:
                            outcome = assigner.assign(
                                student_id=student_id, event_id=int(event_id),
                                competition_level=self.level_var.get(),
                            )
                            assigned += 1
                        except ValueError as exc:
                            message = str(exc)
                            if "already assigned" not in message.casefold():
                                skipped.append(f'{choice["pin_number"]}: {choice["source_event_name"]} — {message}')
            self.refresh_students()
            summary = f"New assignments: {assigned}\nExceptions: {len(skipped)}"
            if skipped:
                summary += "\n\n" + "\n".join(skipped[:30])
                if len(skipped) > 30:
                    summary += f"\n…and {len(skipped) - 30} more."
            messagebox.showinfo("Bulk event processing complete", summary, parent=self)
        except Exception as exc:
            messagebox.showerror("Bulk processing failed", str(exc), parent=self)

    def check_eligibility(self):
        student_ids = [int(item) for item in self.table.get_children()]
        if not student_ids:
            messagebox.showwarning("No participants", "There are no visible participants to check.", parent=self)
            return
        counts = {"ELIGIBLE": 0, "INELIGIBLE": 0, "NEEDS_REVIEW": 0}
        ineligible = []
        try:
            with get_connection() as connection:
                service = StudentService(connection)
                repository = StudentRepository(connection)
                for student_id in student_ids:
                    row = repository.get(student_id)
                    if row is None or not row["is_active"]:
                        continue
                    result = service.evaluate_eligibility(student_id, self.level_var.get())
                    counts[result["status"]] = counts.get(result["status"], 0) + 1
                    if result["status"] == "INELIGIBLE":
                        ineligible.append(f"{row['pin_number']} · {row['participant_name']}")
            checked = sum(counts.values())
            summary = (
                f"{self.level_var.get()} eligibility — {checked} checked\n"
                f"Eligible: {counts['ELIGIBLE']}   Ineligible: {counts['INELIGIBLE']}   "
                f"Needs review: {counts['NEEDS_REVIEW']}"
            )
            if ineligible:
                summary += "\n\nIneligible:\n" + "\n".join(ineligible[:12])
                if len(ineligible) > 12:
                    summary += f"\n…and {len(ineligible) - 12} more."
            messagebox.showinfo("Eligibility summary", summary, parent=self)
        except Exception as exc:
            messagebox.showerror("Eligibility check failed", str(exc), parent=self)


class StaffManagementWindow(WorkspaceWindow):
    """Manage college-supplied faculty and assign participating faculty to staff games."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Faculty & Staff Management")
        fit_window(self, 1180, 700, 760, 500)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {
            f'{row["college_code"]} · {row["name"]}': row["id"] for row in self.colleges
        }
        self.staff_event_options = {}
        self.staff_filter_var = tk.StringVar(value="All Colleges")
        self.selected_staff_id = None
        self.selected_staff_college_id = None
        self._build()
        self.refresh_staff()

    def _build(self):
        ctk.CTkLabel(self, text="Faculty & Staff Management", font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(self, text="Maintain participating faculty and officiating staff supplied by each college.").pack(anchor="w", padx=20, pady=(0, 12))
        form = ctk.CTkFrame(self)
        form.pack(fill="x", padx=20, pady=(0, 10))
        self.name_entry = ctk.CTkEntry(form, placeholder_text="Staff full name", width=220)
        self.code_entry = ctk.CTkEntry(form, placeholder_text="Staff code (optional)", width=150)
        self.designation_entry = ctk.CTkEntry(form, placeholder_text="Designation", width=150)
        self.mobile_entry = ctk.CTkEntry(form, placeholder_text="Mobile", width=140)
        self.name_entry.grid(row=0, column=0, padx=6, pady=10)
        self.code_entry.grid(row=0, column=1, padx=6, pady=10)
        self.designation_entry.grid(row=0, column=2, padx=6, pady=10)
        self.mobile_entry.grid(row=0, column=3, padx=6, pady=10)
        self.gender_var = tk.StringVar(value="Male")
        self.category_var = tk.StringVar(value="Participating Faculty")
        ctk.CTkOptionMenu(form, values=["Male", "Female", "Other"], variable=self.gender_var, width=110).grid(row=0, column=4, padx=6, pady=10)
        ctk.CTkOptionMenu(form, values=["Participating Faculty", "Officiating"], variable=self.category_var, width=190).grid(row=0, column=5, padx=6, pady=10)
        ctk.CTkButton(form, text="Add Staff", command=self.add_staff, width=150).grid(row=0, column=6, padx=6, pady=10, sticky="w")
        ctk.CTkButton(form, text="Clear", command=self.clear_staff_form, width=90, fg_color="gray").grid(row=0, column=7, padx=6, pady=10, sticky="w")

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 8))
        self.staff_search_entry = ctk.CTkEntry(
            toolbar, placeholder_text="Search staff name, CFMS ID or mobile", width=280)
        self.staff_search_entry.pack(side="left")
        self.staff_search_entry.bind("<KeyRelease>", lambda _event: self.refresh_staff())
        ctk.CTkOptionMenu(toolbar, values=["All Colleges", *self.college_options.keys()], variable=self.staff_filter_var, command=lambda _value: self.refresh_staff(), width=250).pack(side="left", padx=6)
        ctk.CTkButton(toolbar, text="Select All", command=self.select_all_staff, width=105).pack(side="left", padx=4)
        ctk.CTkButton(toolbar, text="Approve Selected", command=self.approve_selected_staff, fg_color="#237A4B", width=145).pack(side="left", padx=4)
        ctk.CTkButton(toolbar, text="Reject Selected", command=self.reject_selected_staff, fg_color="#A66A22", width=165).pack(side="left", padx=4)
        self.count_label = ctk.CTkLabel(toolbar, text="0 staff")
        self.count_label.pack(side="right")

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        columns = ("name", "college", "gender", "category", "designation", "mobile", "games", "approval")
        self.table = ttk.Treeview(frame, columns=columns, show="headings", selectmode="extended")
        for key, label, width in (
            ("name", "Staff name", 200), ("college", "College", 260),
            ("gender", "Gender", 90), ("category", "Staff category", 180),
            ("designation", "Designation", 160), ("mobile", "Mobile", 130),
            ("games", "Games", 240), ("approval", "Approval", 110),
        ):
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        _add_horizontal_scrollbar(self.table, frame)
        self.table.bind("<<TreeviewSelect>>", self.on_staff_selected)
        ctk.CTkButton(toolbar, text="Delete Selected", command=self.delete_selected_staff, fg_color="#A33B3B", width=145).pack(side="left", padx=6)

    def select_all_staff(self):
        self.table.selection_set(self.table.get_children())

    def approve_selected_staff(self):
        selected = self.table.selection()
        if not selected:
            messagebox.showwarning("Select staff", "Select one or more staff records first.", parent=self)
            return
        try:
            with get_connection() as connection:
                pending = []
                for item in selected:
                    row = connection.execute("SELECT * FROM staff_members WHERE id=? AND is_active=1", (int(item),)).fetchone()
                    if row is not None and row["approval_status"] == "PENDING":
                        pending.append(row)
                if not pending:
                    messagebox.showinfo("Nothing to approve", "None of the selected staff records are pending approval.", parent=self)
                    return
                if not messagebox.askyesno("Confirm staff approval", f"Approve {len(pending)} pending staff member(s)? Verify their details before confirming.", parent=self):
                    return
                service = StaffService(connection)
                approved = sum(1 for row in pending if service.approve_staff(int(row["id"])))
            self.refresh_staff()
            messagebox.showinfo("Approval complete", f"Approved {approved} staff member(s).", parent=self)
        except Exception as exc:
            messagebox.showerror("Staff approval failed", str(exc), parent=self)

    def reject_selected_staff(self):
        selected = self.table.selection()
        if not selected:
            messagebox.showwarning("Select staff", "Select one or more staff records first.", parent=self)
            return
        try:
            with get_connection() as connection:
                pending = []
                for item in selected:
                    row = connection.execute(
                        "SELECT id FROM staff_members WHERE id=? AND is_active=1 AND approval_status!='REJECTED'",
                        (int(item),),
                    ).fetchone()
                    if row is not None:
                        pending.append(int(row["id"]))
                if not pending:
                    messagebox.showinfo("Nothing to reject", "None of the selected staff records are pending approval.", parent=self)
                    return
                if not messagebox.askyesno(
                    "Confirm rejection",
                    f"Reject {len(pending)} selected staff member(s), including already-approved staff?",
                    parent=self,
                ):
                    return
                service = StaffService(connection)
                rejected = sum(1 for staff_id in pending if service.reject_staff(staff_id))
            self.refresh_staff()
            messagebox.showinfo("Rejection complete", f"Rejected {rejected} staff member(s).", parent=self)
        except Exception as exc:
            messagebox.showerror("Staff rejection failed", str(exc), parent=self)

    def add_staff(self):
        college_id = self.selected_staff_college_id
        if college_id is None:
            college_id = self.college_options.get(self.staff_filter_var.get())
        if college_id is None:
            messagebox.showwarning("Select college", "Choose a specific college in the list filter before adding staff.", parent=self)
            return
        try:
            category = "PARTICIPATING_FACULTY" if self.category_var.get() == "Participating Faculty" else "OFFICIATING"
            with get_connection() as connection:
                service = StaffService(connection)
                values = {
                    "college_id": college_id,
                    "full_name": self.name_entry.get(),
                    "staff_code": self.code_entry.get() or None,
                    "designation": self.designation_entry.get() or None,
                    "mobile": self.mobile_entry.get() or None,
                    "gender": self.gender_var.get(),
                    "staff_category": category,
                }
                if self.selected_staff_id is None:
                    service.create_staff(**values)
                    message = "Staff record created."
                else:
                    service.update_staff(self.selected_staff_id, **values)
                    message = "Staff record updated."
            self.clear_staff_form()
            self.refresh_staff()
            messagebox.showinfo("Staff saved", message, parent=self)
        except Exception as exc:
            messagebox.showerror("Staff record failed", str(exc), parent=self)

    def on_staff_selected(self, _event=None):
        selection = self.table.selection()
        if not selection:
            return
        staff_id = int(selection[0])
        try:
            with get_connection() as connection:
                row = connection.execute(
                    "SELECT * FROM staff_members WHERE id=? AND is_active=1", (staff_id,)
                ).fetchone()
            if row is None:
                return
            self.selected_staff_id = staff_id
            self.selected_staff_college_id = int(row["college_id"])
            for entry, value in (
                (self.name_entry, row["full_name"]),
                (self.code_entry, row["staff_code"]),
                (self.designation_entry, row["designation"]),
                (self.mobile_entry, row["mobile"]),
            ):
                entry.delete(0, "end")
                entry.insert(0, value or "")
            self.gender_var.set(row["gender"] or "Male")
            self.category_var.set(
                "Participating Faculty" if row["staff_category"] == "PARTICIPATING_FACULTY" else "Officiating"
            )
        except Exception as exc:
            messagebox.showerror("Staff load failed", str(exc), parent=self)

    def clear_staff_form(self):
        self.selected_staff_id = None
        self.selected_staff_college_id = None
        for entry in (self.name_entry, self.code_entry, self.designation_entry, self.mobile_entry):
            entry.delete(0, "end")
        for item in self.table.selection():
            self.table.selection_remove(item)

    def delete_selected_staff(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select staff", "Select one or more staff records first.", parent=self)
            return
        count = len(selection)
        if not messagebox.askyesno(
            "Permanently delete staff",
            f"Permanently delete {count} selected staff record(s) and their linked event assignments? "
            "This cannot be undone.",
            icon="warning",
            parent=self,
        ):
            return
        try:
            with get_connection() as connection:
                service = StaffService(connection)
                deleted = sum(1 for item in selection if service.delete_staff(int(item)))
            self.clear_staff_form()
            self.refresh_staff()
            messagebox.showinfo("Staff deleted", f"Deleted {deleted} staff record(s).", parent=self)
        except Exception as exc:
            messagebox.showerror("Staff deletion failed", str(exc), parent=self)

    def refresh_staff(self):
        try:
            with get_connection() as connection:
                college_id = self.college_options.get(self.staff_filter_var.get()) if self.staff_filter_var.get() != "All Colleges" else None
                rows = StaffService(connection).list_staff(
                    college_id=college_id, search=self.staff_search_entry.get())
                assignments = connection.execute(
                    """SELECT a.staff_id, e.event_name, cl.code AS level_code
                       FROM staff_event_assignments a JOIN staff_events e ON e.id=a.staff_event_id
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       ORDER BY e.event_name"""
                ).fetchall()
                staff_event_labels = {}
                for assignment in assignments:
                    staff_event_labels.setdefault(int(assignment["staff_id"]), []).append(
                        f'{assignment["event_name"]} ({assignment["level_code"]})')
            self.table.delete(*self.table.get_children())
            for row in rows:
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["full_name"], f'{row["college_code"]} · {row["college_name"]}',
                    row["gender"] or "", row["staff_category"].replace("_", " ").title(),
                    row["designation"] or "", row["mobile"] or "",
                    ", ".join(staff_event_labels.get(int(row["id"]), [])) or "—",
                    row["approval_status"],
                ))
            self.count_label.configure(text=f"{len(rows)} staff")
            self.refresh_staff_events()
        except Exception as exc:
            messagebox.showerror("Staff list failed", str(exc), parent=self)
