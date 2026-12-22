from __future__ import annotations

import csv
import tkinter as tk
from openpyxl import Workbook
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from ipsgm.database.connection import get_connection
from ipsgm.repositories.student_repository import StudentRepository
from ipsgm.services.college_service import CollegeService
from ipsgm.services.event_service import EventService
from ipsgm.services.student_service import StudentService
from ipsgm.services.staff_service import StaffService
from ipsgm.services.participant_assignment_service import ParticipantAssignmentService
from ipsgm.services.fee_calculation_service import FeeCalculationService
from ipsgm.services.payment_service import PaymentService
from ipsgm.services.payment_receipt_pdf_service import PaymentReceiptPDFService
from ipsgm.services.room_allocation_service import RoomAllocationService, ensure_default_host_college
from ipsgm.services.event_points_service import EventPointsService
from ipsgm.ui.window_utils import fit_window, set_app_icon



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
        set_app_icon(self)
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

    def _set_approval_cell_overlays(self, table, statuses):
        """Draw real coloured status cells over the existing Approval column only."""
        old = getattr(self, "_approval_cell_labels", {})
        for label in old.values():
            try:
                label.destroy()
            except tk.TclError:
                pass
        labels = {}
        colors = {
            "APPROVED": ("#DCFCE7", "#166534"),
            "PENDING": ("#FEF3C7", "#92400E"),
            "REJECTED": ("#FEE2E2", "#991B1B"),
        }
        for item_id, raw_status in statuses.items():
            status = str(raw_status or "PENDING").strip().upper()
            if status not in colors:
                status = "PENDING"
            background, foreground = colors[status]
            labels[item_id] = tk.Label(
                table.master, text=status, bg=background, fg=foreground,
                font=("Segoe UI", 9, "bold"), relief="flat", bd=0,
                anchor="center", cursor="hand2",
            )
            labels[item_id].bind(
                "<Button-1>",
                lambda _event, iid=item_id: (table.selection_set(iid), table.focus(iid)),
            )
        self._approval_cell_labels = labels
        self._approval_cell_table = table

        def render():
            if not table.winfo_exists():
                return
            for item_id, label in labels.items():
                if not label.winfo_exists():
                    continue
                bounds = table.bbox(item_id, "approval")
                if not bounds:
                    label.place_forget()
                    continue
                x, y, width, height = bounds
                label.place(
                    x=table.winfo_x() + x, y=table.winfo_y() + y,
                    width=width, height=height,
                )
                label.lift()

        self._render_approval_cells = render
        table.bind("<Configure>", lambda _event: self.after_idle(render), add="+")
        table.bind("<MouseWheel>", lambda _event: self.after_idle(render), add="+")
        table.bind("<Button-4>", lambda _event: self.after_idle(render), add="+")
        table.bind("<Button-5>", lambda _event: self.after_idle(render), add="+")
        self.after_idle(render)

    def _render_approval_cells(self):
        pass

    def go_back(self):
        dashboard = self._dashboard
        self.destroy()
        if dashboard is not None and dashboard.winfo_exists():
            dashboard.deiconify()
            dashboard.lift()
            # Restoring a withdrawn root can discard its previous zoomed state.
            fit_window(dashboard, maximize=True)
            if hasattr(dashboard, "refresh_colleges"):
                dashboard.refresh_colleges()


class StudentManagementWindow(WorkspaceWindow):
    def __init__(self, master):
        super().__init__(master)
        self.title("Participant Management")
        fit_window(self, 1280, 860, 900, 600, maximize=True)
        self.college_service = CollegeService()
        self.colleges = self.college_service.list_colleges()
        self.college_lookup = {f"{row['college_code']} · {row['name']}": row["id"] for row in self.colleges}
        self.student_filter_var = tk.StringVar(value="All Colleges")
        self.gender_filter_var = tk.StringVar(value="All Genders")
        self.approval_filter_var = tk.StringVar(value="All Approval Statuses")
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
        self.gender_var = tk.StringVar(value="Male")

        for col, widget in enumerate((self.pin_entry, self.name_entry), start=0):
            widget.grid(row=1, column=col, padx=8, pady=8, sticky="ew")
        ctk.CTkOptionMenu(form, values=["Male", "Female", "Other"], variable=self.gender_var, width=110).grid(row=1, column=2, padx=8, pady=8, sticky="ew")
        for col in range(3):
            form.grid_columnconfigure(col, weight=1)

        actions = ctk.CTkScrollableFrame(
            self, orientation="horizontal", height=48, fg_color="transparent")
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
        ctk.CTkButton(actions, text="Edit Sports / Games", command=self.edit_student_events, width=170).pack(side="left", padx=4)

        toolbar = ctk.CTkScrollableFrame(
            self, orientation="horizontal", height=46,
            fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 5))
        self.search_entry = ctk.CTkEntry(toolbar, placeholder_text="Search PIN or participant name", width=320)
        self.search_entry.pack(side="left")
        self.search_entry.bind("<KeyRelease>", lambda _event: self.refresh_students())
        ctk.CTkOptionMenu(toolbar, values=["All Colleges", *self.college_lookup.keys()], variable=self.student_filter_var, command=lambda _value: self.refresh_students(), width=250).pack(side="left", padx=6)
        ctk.CTkOptionMenu(toolbar, values=["All Genders", "Male", "Female", "Other"], variable=self.gender_filter_var, command=lambda _value: self.refresh_students(), width=125).pack(side="left", padx=5)
        ctk.CTkOptionMenu(toolbar, values=["All Approval Statuses", "PENDING", "APPROVED", "REJECTED"], variable=self.approval_filter_var, command=lambda _value: self.refresh_students(), width=175).pack(side="left", padx=5)
        self.level_var = tk.StringVar(value="Regional")
        ctk.CTkOptionMenu(
            toolbar, values=["Regional", "State"], variable=self.level_var,
            command=lambda _value: self.refresh_students(), width=120
        ).pack(side="left", padx=8)
        self.count_label = ctk.CTkLabel(toolbar, text="0 participants")
        self.count_label.pack(side="right")

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 10))
        columns = ("pin", "name", "college", "gender", "sports", "games", "approval")
        self.table = ttk.Treeview(frame, columns=columns, show="headings", selectmode="extended")
        headings = {"pin": ("PIN", 150), "name": ("Participant", 220), "college": ("College", 260), "gender": ("Gender", 90), "sports": ("Sports", 220), "games": ("Games", 220), "approval": ("Approval", 120)}
        for key, (label, width) in headings.items():
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=lambda first, last: (
            scroll.set(first, last), self.after_idle(self._render_approval_cells)
        ))
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        _add_horizontal_scrollbar(self.table, frame)
        self.table.bind("<<TreeviewSelect>>", self.on_student_selected)
        self.table.bind("<Double-1>", self.show_student_eligibility_reason)

    def _bool_value(self, value):
        return True if value == "Yes" else False if value == "No" else None

    def save_student(self):
        try:
            payload = {
                "pin_number": self.pin_entry.get().strip().upper(),
                "participant_name": self.name_entry.get(),
                "gender": self.gender_var.get(),
            }
            with get_connection() as connection:
                service = StudentService(connection)
                if self.selected_student_id is None:
                    college_id = self.college_lookup.get(self.student_filter_var.get())
                    if college_id is None:
                        raise ValueError("Choose a college in the list filter before adding a student.")
                    payload.update({"college_id": college_id})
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
            self.name_entry.delete(0, "end")
            self.name_entry.insert(0, row["participant_name"] or "")
            self.gender_var.set(row["gender"] or "Male")
            self.save_button.configure(text="Update Student", state="normal")
            self.approve_button.configure(state="normal")
        except Exception as exc:
            messagebox.showerror("Participant load failed", str(exc), parent=self)

    def edit_student_events(self):
        selection = self.table.selection()
        if len(selection) != 1:
            messagebox.showwarning("Select one student", "Select exactly one student to edit their sports and games.", parent=self)
            return
        student_id = int(selection[0])
        try:
            with get_connection() as connection:
                student = StudentRepository(connection).get(student_id)
                if student is None or not student["is_active"]:
                    raise ValueError("Active student record not found.")
                events = connection.execute(
                    """SELECT id, event_name, sport_type, gender_category
                       FROM events WHERE is_active=1
                         AND (gender_category='Mixed' OR gender_category=?)
                       ORDER BY sport_type, event_name""",
                    (student["gender"],),
                ).fetchall()
                preferences = connection.execute(
                    """SELECT DISTINCT event_id FROM participant_event_preferences
                       WHERE student_id=? AND event_id IS NOT NULL
                         AND match_status IN ('MATCHED','ASSIGNED')""",
                    (student_id,),
                ).fetchall()
                assignments = connection.execute(
                    """SELECT DISTINCT event_id FROM event_assignments
                       WHERE student_id=? AND is_active=1""", (student_id,)
                ).fetchall()
                selected_ids = {int(row["event_id"]) for row in preferences}
                selected_ids.update(int(row["event_id"]) for row in assignments)
            if not events:
                messagebox.showinfo("No events", "No active sports or games are configured for this student's gender.", parent=self)
                return
            dialog = ctk.CTkToplevel(self)
            dialog.title(f"Edit Sports / Games · {student['participant_name']}")
            fit_window(dialog, 620, 700, 480, 420)
            dialog.transient(self)
            dialog.grab_set()
            ctk.CTkLabel(dialog, text=f'{student["participant_name"]} · {student["pin_number"]}',
                font=ctk.CTkFont(size=18, weight="bold")).pack(anchor="w", padx=18, pady=(16, 8))
            ctk.CTkLabel(dialog, text="Select the student's sports and games. Existing imported choices are preselected.",
                wraplength=560, justify="left").pack(anchor="w", padx=18, pady=(0, 10))
            body = ctk.CTkScrollableFrame(dialog, height=510)
            body.pack(fill="both", expand=True, padx=18, pady=(0, 10))
            vars_by_id = {}
            for event in events:
                event_id = int(event["id"])
                var = tk.BooleanVar(value=event_id in selected_ids)
                vars_by_id[event_id] = var
                group = "Sport" if str(event["sport_type"]).casefold() == "athletics" else "Game"
                ctk.CTkCheckBox(body, text=f'{group} · {event["event_name"]}', variable=var).pack(anchor="w", padx=8, pady=5)
            footer = ctk.CTkFrame(dialog, fg_color="transparent")
            footer.pack(fill="x", padx=18, pady=(0, 16))
            def save_choices():
                chosen = {event_id for event_id, var in vars_by_id.items() if var.get()}
                try:
                    with get_connection() as connection:
                        batch = connection.execute(
                            """SELECT import_batch_id FROM participant_event_preferences
                               WHERE student_id=? ORDER BY id LIMIT 1""", (student_id,)
                        ).fetchone()
                        if batch is None:
                            batch = connection.execute(
                                "SELECT source_import_batch FROM students WHERE id=?", (student_id,)
                            ).fetchone()
                        batch_id = batch["import_batch_id"] if batch and "import_batch_id" in batch.keys() else (
                            batch["source_import_batch"] if batch else None)
                        if not batch_id:
                            raise ValueError("This student has no import batch linked. Re-import the student workbook before editing event choices.")
                        valid_batch = connection.execute("SELECT id FROM import_batches WHERE id=?", (batch_id,)).fetchone()
                        if valid_batch is None:
                            raise ValueError("The student's original import batch is unavailable. Re-import the student workbook first.")
                        existing_rows = connection.execute(
                            "SELECT id, event_id FROM participant_event_preferences WHERE student_id=?",
                            (student_id,),
                        ).fetchall()
                        event_by_id = {int(event["id"]): event for event in events}
                        for old in existing_rows:
                            if old["event_id"] is not None and int(old["event_id"]) in chosen:
                                continue
                            connection.execute("DELETE FROM participant_event_preferences WHERE id=?", (int(old["id"]),))
                        removed_assignments = connection.execute(
                            """SELECT id, event_id FROM event_assignments
                               WHERE student_id=? AND is_active=1""", (student_id,)
                        ).fetchall()
                        for assignment in removed_assignments:
                            if int(assignment["event_id"]) not in chosen:
                                connection.execute(
                                    "DELETE FROM event_chest_numbers WHERE assignment_id=?",
                                    (int(assignment["id"]),),
                                )
                                connection.execute(
                                    "DELETE FROM event_assignments WHERE id=?",
                                    (int(assignment["id"]),),
                                )
                        retained = {
                            int(row["event_id"]) for row in existing_rows
                            if row["event_id"] is not None and int(row["event_id"]) in chosen
                        }
                        retained.update(
                            int(row["event_id"]) for row in removed_assignments
                            if int(row["event_id"]) in chosen
                        )
                        for event_id in chosen - retained:
                            event = event_by_id[event_id]
                            connection.execute(
                                """INSERT INTO participant_event_preferences
                                   (student_id, import_batch_id, source_event_name, event_id, match_status)
                                   VALUES (?, ?, ?, ?, 'MATCHED')""",
                                (student_id, batch_id, event["event_name"], event_id),
                            )
                    dialog.destroy()
                    self.refresh_students()
                    messagebox.showinfo("Choices updated", "Student sports and games were updated.", parent=self)
                except Exception as exc:
                    messagebox.showerror("Event update failed", str(exc), parent=dialog)
            ctk.CTkButton(footer, text="Save Changes", command=save_choices, width=140).pack(side="right")
            ctk.CTkButton(footer, text="Cancel", command=dialog.destroy, fg_color="gray", width=100).pack(side="right", padx=8)
        except Exception as exc:
            messagebox.showerror("Could not edit events", str(exc), parent=self)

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
                blocked_pins = [item.split(":", 1)[0] for item in blocked[:8]]
                summary += f"\nCould not approve: {len(blocked)}. Check Eligibility for details."
                if blocked_pins:
                    summary += "\nPINs: " + ", ".join(blocked_pins)
                if len(blocked) > len(blocked_pins):
                    summary += f" (+{len(blocked) - len(blocked_pins)} more)"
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
        for entry in (self.pin_entry, self.name_entry):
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
                if self.gender_filter_var.get() != "All Genders":
                    rows = [row for row in rows if str(row["gender"] or "").casefold() == self.gender_filter_var.get().casefold()]
                if self.approval_filter_var.get() != "All Approval Statuses":
                    rows = [row for row in rows if str(row["approval_status"] or "PENDING").upper() == self.approval_filter_var.get()]
                assignments = connection.execute(
                    """SELECT a.student_id, e.event_name, e.sport_type, cl.code AS level_code
                       FROM event_assignments a JOIN events e ON e.id=a.event_id
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       WHERE a.is_active=1 ORDER BY e.event_name"""
                ).fetchall()
                event_labels = {}
                for assignment in assignments:
                    bucket = "sports" if str(assignment["sport_type"]).casefold() == "athletics" else "games"
                    target = event_labels.setdefault(int(assignment["student_id"]), {"sports": [], "games": []})[bucket]
                    if assignment["event_name"] not in target:
                        target.append(assignment["event_name"])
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
                    if label:
                        label = label.replace(" [UNMATCHED]", "").strip()
                        if label not in target:
                            target.append(label)
            self.table.delete(*self.table.get_children())
            approval_statuses = {}
            for row in rows:
                status = str(row["approval_status"] or "PENDING").strip().upper()
                approval_statuses[str(row["id"])] = status
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["pin_number"], row["participant_name"], row["college_name"],
                    row["gender"] or "",
                    ", ".join(event_labels.get(int(row["id"]), {}).get("sports", [])) or "—",
                    ", ".join(event_labels.get(int(row["id"]), {}).get("games", [])) or "—",
                    "",
                ))
            self._set_approval_cell_overlays(self.table, approval_statuses)
            self.count_label.configure(text=f"{len(rows)} participants")

        except Exception as exc:
            messagebox.showerror("Database error", str(exc), parent=self)

    @staticmethod
    def _approval_display(status):
        """Keep the approval label in its existing column with a visible status colour."""
        normalized = str(status or "PENDING").strip().upper()
        if normalized == "APPROVED":
            return "🟢 APPROVED"
        if normalized == "REJECTED":
            return "🔴 REJECTED"
        return "🟡 PENDING"

    def show_student_eligibility_reason(self, event=None):
        """Double-click a student to inspect the current eligibility decision."""
        item = self.table.identify_row(event.y) if event is not None else ""
        if not item:
            return
        try:
            with get_connection() as connection:
                result = StudentService(connection).evaluate_eligibility(
                    int(item), self.level_var.get()
                )
            if result.get("status") != "INELIGIBLE":
                if result.get("status") == "NEEDS_REVIEW":
                    details = result.get("reviews") or ["Eligibility needs manual review."]
                    messagebox.showinfo(
                        "Eligibility review", "\n".join(str(value) for value in details),
                        parent=self,
                    )
                else:
                    messagebox.showinfo(
                        "Eligible", "This student is eligible for the selected competition level.",
                        parent=self,
                    )
                return
            reasons = result.get("errors") or ["The eligibility rules marked this student ineligible, but no detailed reason was returned."]
            messagebox.showwarning(
                "Student is ineligible",
                f'{self.level_var.get()} eligibility reasons:\n\n'
                + "\n".join(f"• {reason}" for reason in reasons),
                parent=self,
            )
        except Exception as exc:
            messagebox.showerror("Eligibility check failed", str(exc), parent=self)


class StaffTeamSettingsWindow(ctk.CTkToplevel):
    """Configure staff events as individual competitions or college teams."""
    def __init__(self, master):
        super().__init__(master)
        self.title("Staff Team Settings")
        self.geometry("760x620")
        self.minsize(620, 460)
        self.transient(master)
        self.rows = {}
        with get_connection() as connection:
            self.events = StaffService(connection).list_staff_event_settings()
        ctk.CTkLabel(self, text="Staff Event Settings", font=ctk.CTkFont(size=23, weight="bold")).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(self, text="Choose whether each staff game is individual or a college team. Team size and substitutes control the permitted roster.", wraplength=700, justify="left", text_color=("gray40", "gray70")).pack(anchor="w", padx=20, pady=(0, 12))
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(0, 4))
        for label, width in (("Event", 330), ("Format", 130), ("Players", 90), ("Subs", 80)):
            ctk.CTkLabel(header, text=label, width=width, anchor="w").pack(side="left", padx=4)
        body = ctk.CTkScrollableFrame(self, height=390)
        body.pack(fill="both", expand=True, padx=20, pady=(0, 10))
        for event in self.events:
            event_id = int(event["id"])
            max_players = int(event["max_on_field"])
            mode = tk.StringVar(value="Team" if event["event_format"] == "TEAM" else "Individual")
            row = ctk.CTkFrame(body)
            row.pack(fill="x", pady=3)
            ctk.CTkLabel(row, text=f'{event["event_name"]} · {event["gender_category"]}', width=330, anchor="w").pack(side="left", padx=6, pady=7)
            ctk.CTkOptionMenu(row, values=["Individual", "Team"], variable=mode, width=125).pack(side="left", padx=4)
            players = ctk.CTkEntry(row, width=82)
            players.pack(side="left", padx=4)
            players.insert(0, str(max_players))
            substitutes = ctk.CTkEntry(row, width=72)
            substitutes.pack(side="left", padx=4)
            substitutes.insert(0, str(int(event["max_substitutes"])))
            self.rows[event_id] = (mode, players, substitutes)
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=20, pady=(0, 16))
        ctk.CTkButton(footer, text="Save Settings", width=145, command=self.save_settings).pack(side="right")
        ctk.CTkButton(footer, text="Cancel", width=100, fg_color="gray", command=self.destroy).pack(side="right", padx=8)
    def save_settings(self):
        try:
            with get_connection() as connection:
                service = StaffService(connection)
                for event_id, (mode, players_entry, substitutes_entry) in self.rows.items():
                    players = int(players_entry.get().strip())
                    substitutes = int(substitutes_entry.get().strip())
                    event_format = "TEAM" if mode.get() == "Team" else "INDIVIDUAL"
                    if event_format == "Individual":
                        substitutes = 0
                    service.update_staff_event_settings(
                        staff_event_id=event_id, event_format=event_format,
                        max_on_field=players, max_substitutes=substitutes,
                    )
            messagebox.showinfo("Settings saved", "Staff event team settings were saved.", parent=self)
            self.destroy()
        except Exception as exc:
            messagebox.showerror("Settings not saved", str(exc), parent=self)

class StaffManagementWindow(WorkspaceWindow):
    """Manage college-supplied faculty and officiating staff."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Faculty & Staff Management")
        fit_window(self, 1180, 700, 760, 500, maximize=True)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {
            f'{row["college_code"]} · {row["name"]}': row["id"] for row in self.colleges
        }
        self.staff_event_options = {}
        self.staff_filter_var = tk.StringVar(value="All Colleges")
        self.gender_filter_var = tk.StringVar(value="All Genders")
        self.approval_filter_var = tk.StringVar(value="All Approval Statuses")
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
        ctk.CTkOptionMenu(toolbar, values=["All Genders", "Male", "Female", "Other"], variable=self.gender_filter_var, command=lambda _value: self.refresh_staff(), width=125).pack(side="left", padx=5)
        ctk.CTkOptionMenu(toolbar, values=["All Approval Statuses", "PENDING", "APPROVED", "REJECTED"], variable=self.approval_filter_var, command=lambda _value: self.refresh_staff(), width=175).pack(side="left", padx=5)
        ctk.CTkButton(toolbar, text="Select All", command=self.select_all_staff, width=105).pack(side="left", padx=4)
        ctk.CTkButton(toolbar, text="Approve Selected", command=self.approve_selected_staff, fg_color="#237A4B", width=145).pack(side="left", padx=4)
        ctk.CTkButton(toolbar, text="Reject Selected", command=self.reject_selected_staff, fg_color="#A66A22", width=165).pack(side="left", padx=4)
        ctk.CTkButton(toolbar, text="Edit Games", command=self.edit_staff_games, width=120).pack(side="left", padx=4)
        ctk.CTkButton(toolbar, text="Team Settings", command=self.open_team_settings, width=130).pack(side="left", padx=4)
        self.count_label = ctk.CTkLabel(toolbar, text="0 staff")
        self.count_label.pack(side="right")

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        columns = ("cfms_id", "name", "college", "gender", "category", "games", "approval")
        self.table = ttk.Treeview(frame, columns=columns, show="headings", selectmode="extended")
        for key, label, width in (
            ("cfms_id", "CFMS ID", 140), ("name", "Staff name", 200),
            ("college", "College", 260), ("gender", "Gender", 90),
            ("category", "Staff category", 180), ("games", "Games", 280),
            ("approval", "Approval", 110),
        ):
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=lambda first, last: (
            scroll.set(first, last), self.after_idle(self._render_approval_cells)
        ))
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        _add_horizontal_scrollbar(self.table, frame)
        self.table.bind("<<TreeviewSelect>>", self.on_staff_selected)
        ctk.CTkButton(toolbar, text="Delete Selected", command=self.delete_selected_staff, fg_color="#A33B3B", width=145).pack(side="left", padx=6)

    def open_team_settings(self):
        StaffTeamSettingsWindow(self)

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
                    messagebox.showinfo("Nothing to approve", "None of the selected staff records can be rejected.", parent=self)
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

    def edit_staff_games(self):
        selection = self.table.selection()
        if len(selection) != 1:
            messagebox.showwarning(
                "Select one staff member",
                "Select exactly one staff member to edit their games.", parent=self)
            return
        staff_id = int(selection[0])
        try:
            with get_connection() as connection:
                staff = connection.execute(
                    "SELECT * FROM staff_members WHERE id=? AND is_active=1", (staff_id,)
                ).fetchone()
                if staff is None:
                    raise ValueError("Active staff record not found.")
                if staff["staff_category"] != "PARTICIPATING_FACULTY":
                    raise ValueError(
                        "Only Participating Faculty can be assigned staff games. "
                        "Officiating staff do not have game entries.")
                events = connection.execute(
                    """SELECT id, event_name FROM staff_events
                       WHERE is_active=1 AND gender_category=?
                       ORDER BY event_name""", (staff["gender"],)
                ).fetchall()
                existing_rows = connection.execute(
                    """SELECT a.id, a.staff_event_id, cl.code AS level_code
                       FROM staff_event_assignments a
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       WHERE a.staff_id=?""", (staff_id,)
                ).fetchall()
            if not events:
                messagebox.showinfo(
                    "No games",
                    "No active staff games are configured for this staff member's gender.",
                    parent=self)
                return

            # One selection controls the staff member's game list for both
            # competition levels. There is no separate Regional/State selector.
            dialog = ctk.CTkFrame(self, corner_radius=12, border_width=2)
            dialog.place(relx=0.5, rely=0.5, relwidth=0.72, relheight=0.78, anchor="center")
            dialog.lift()
            ctk.CTkLabel(
                dialog,
                text=f'{staff["full_name"]} · {staff["staff_code"] or "No CFMS ID"}',
                font=ctk.CTkFont(size=18, weight="bold")
            ).pack(anchor="w", padx=18, pady=(16, 4))
            ctk.CTkLabel(
                dialog,
                text="Select the games for this staff member. The selection applies to Regional and State.",
                text_color=("gray35", "gray70"), wraplength=760, justify="left"
            ).pack(anchor="w", padx=18, pady=(0, 10))

            existing_events = {int(row["staff_event_id"]) for row in existing_rows}
            vars_by_id = {}
            body = ctk.CTkScrollableFrame(dialog)
            body.pack(fill="both", expand=True, padx=18, pady=(0, 10))
            for event in events:
                event_id = int(event["id"])
                var = tk.BooleanVar(value=event_id in existing_events)
                vars_by_id[event_id] = var
                ctk.CTkCheckBox(
                    body, text=event["event_name"], variable=var
                ).pack(anchor="w", padx=8, pady=5)

            footer = ctk.CTkFrame(dialog, fg_color="transparent")
            footer.pack(fill="x", padx=18, pady=(0, 16))

            def save_games():
                chosen = {event_id for event_id, var in vars_by_id.items() if var.get()}
                try:
                    with get_connection() as connection:
                        service = StaffService(connection)
                        levels = [
                            str(row["code"]).upper()
                            for row in connection.execute(
                                "SELECT code FROM competition_levels ORDER BY id"
                            ).fetchall()
                        ]
                        current_rows = connection.execute(
                            """SELECT a.id, a.staff_event_id, cl.code AS level_code
                               FROM staff_event_assignments a
                               JOIN competition_levels cl ON cl.id=a.competition_level_id
                               WHERE a.staff_id=?""", (staff_id,)
                        ).fetchall()
                        current = {
                            (str(row["level_code"]).upper(), int(row["staff_event_id"])): int(row["id"])
                            for row in current_rows
                        }
                        connection.execute("SAVEPOINT edit_staff_games")
                        try:
                            for level_code in levels:
                                for event_id in vars_by_id:
                                    key = (level_code, event_id)
                                    if key in current and event_id not in chosen:
                                        assignment_id = current[key]
                                        connection.execute(
                                            "DELETE FROM staff_event_chest_numbers WHERE assignment_id=?",
                                            (assignment_id,))
                                        connection.execute(
                                            "DELETE FROM staff_event_assignments WHERE id=?",
                                            (assignment_id,))
                                    elif key not in current and event_id in chosen:
                                        service.assign_event(
                                            staff_id=staff_id,
                                            staff_event_id=event_id,
                                            competition_level=level_code)
                            connection.execute("RELEASE SAVEPOINT edit_staff_games")
                        except Exception:
                            connection.execute("ROLLBACK TO SAVEPOINT edit_staff_games")
                            connection.execute("RELEASE SAVEPOINT edit_staff_games")
                            raise
                    dialog.destroy()
                    self.refresh_staff()
                    messagebox.showinfo(
                        "Games updated",
                        "Staff games updated for Regional and State.", parent=self)
                except Exception as exc:
                    messagebox.showerror("Game update failed", str(exc), parent=dialog)

            ctk.CTkButton(
                footer, text="Save Changes", command=save_games, width=140
            ).pack(side="right")
            ctk.CTkButton(
                footer, text="Cancel", command=dialog.destroy,
                fg_color="gray", width=100
            ).pack(side="right", padx=8)
        except Exception as exc:
            messagebox.showerror("Could not edit staff games", str(exc), parent=self)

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
                if self.gender_filter_var.get() != "All Genders":
                    rows = [row for row in rows if str(row["gender"] or "").casefold() == self.gender_filter_var.get().casefold()]
                if self.approval_filter_var.get() != "All Approval Statuses":
                    rows = [row for row in rows if str(row["approval_status"] or "PENDING").upper() == self.approval_filter_var.get()]
                assignments = connection.execute(
                    """SELECT DISTINCT a.staff_id, e.event_name
                       FROM staff_event_assignments a JOIN staff_events e ON e.id=a.staff_event_id
                       ORDER BY e.event_name"""
                ).fetchall()
                staff_event_labels = {}
                for assignment in assignments:
                    staff_id = int(assignment["staff_id"])
                    label = assignment["event_name"]
                    if label not in staff_event_labels.setdefault(staff_id, []):
                        staff_event_labels[staff_id].append(label)
            self.table.delete(*self.table.get_children())
            approval_statuses = {}
            for row in rows:
                status = str(row["approval_status"] or "PENDING").strip().upper()
                approval_statuses[str(row["id"])] = status
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["staff_code"] or "—", row["full_name"],
                    f'{row["college_code"]} · {row["college_name"]}',
                    row["gender"] or "", row["staff_category"].replace("_", " ").title(),
                    ", ".join(staff_event_labels.get(int(row["id"]), [])) or "—",
                    "",
                ))
            self._set_approval_cell_overlays(self.table, approval_statuses)
            self.count_label.configure(text=f"{len(rows)} staff")
        except Exception as exc:
            messagebox.showerror("Staff list failed", str(exc), parent=self)


class FeeSummaryWindow(WorkspaceWindow):
    """College-level fee estimate using the official IPSGM fee schedule."""

    def __init__(self, master):
        super().__init__(master)
        self.title("College Fee Summary")
        fit_window(self, 1120, 820, 850, 620, maximize=True)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {
            f'{row["college_code"]} · {row["name"]}': row["id"] for row in self.colleges
        }
        self.college_options = {"All Colleges": None, **self.college_options}
        # Suppress option-menu callbacks until every widget, including the
        # person table, has been constructed.
        self._ui_ready = False
        self._build()
        self._ui_ready = True
        if self.college_options:
            self.after_idle(self.calculate)

    def _build(self):
        ctk.CTkLabel(
            self, text="College Fee Summary",
            font=ctk.CTkFont(size=24, weight="bold")
        ).pack(anchor="w", padx=20, pady=(18, 4))

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 8))
        self.college_var = tk.StringVar(value="All Colleges")
        self.level_var = tk.StringVar(value="Regional")
        ctk.CTkLabel(toolbar, text="College").pack(side="left", padx=(0, 6))
        ctk.CTkOptionMenu(
            toolbar, values=list(self.college_options) or ["No colleges"],
            variable=self.college_var, width=350,
            state="normal" if self.college_options else "disabled",
            command=lambda _v: self.calculate() if self._ui_ready else None,
        ).pack(side="left")
        ctk.CTkLabel(toolbar, text="Competition level").pack(side="left", padx=(14, 6))
        ctk.CTkOptionMenu(
            toolbar, values=["Regional", "State"], variable=self.level_var,
            width=125, command=lambda _v: self.calculate() if self._ui_ready else None,
        ).pack(side="left")
        ctk.CTkButton(toolbar, text="Calculate", command=self.calculate, width=110).pack(side="left", padx=(14, 6))
        ctk.CTkButton(toolbar, text="Record Payment", command=self.open_payment_dialog, width=135).pack(side="left")

        # Keep only the four actionable fee metrics; no institution-strength
        # input or incomplete college-total cards belong on this screen.
        self.fee_cards = ctk.CTkFrame(self, fg_color="transparent")
        self.fee_cards.pack(fill="x", padx=20, pady=(0, 10))
        for column in range(4):
            self.fee_cards.grid_columnconfigure(column, weight=1)
        self.fee_card_values = {}
        fee_card_specs = (
            ("participants", "APPROVED PARTICIPANTS"),
            ("faculty", "APPROVED PARTICIPATING STAFF"),
            ("student_fee", "STUDENT PARTICIPATION FEE"),
            ("faculty_fee", "STAFF PARTICIPATION FEE"),
        )
        for column, (key, label) in enumerate(fee_card_specs):
            card = ctk.CTkFrame(
                self.fee_cards, border_width=1, corner_radius=8,
                border_color=("gray78", "#475569"),
            )
            card.grid(row=0, column=column, sticky="ew", padx=4, pady=4)
            ctk.CTkLabel(
                card, text=label, font=ctk.CTkFont(size=10, weight="bold"),
                text_color=("gray40", "gray70"),
            ).pack(anchor="w", padx=12, pady=(8, 2))
            value = ctk.CTkLabel(card, text="—", font=ctk.CTkFont(size=16, weight="bold"))
            value.pack(anchor="w", padx=12, pady=(0, 9))
            self.fee_card_values[key] = value

        person_toolbar = ctk.CTkFrame(self, fg_color="transparent")
        person_toolbar.pack(fill="x", padx=20, pady=(0, 5))
        ctk.CTkLabel(
            person_toolbar, text="Student & Staff Money Collection",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(side="left")
        ctk.CTkButton(
            person_toolbar, text="Select All", command=self.select_all_people, width=105,
        ).pack(side="left", padx=(12, 6))
        ctk.CTkButton(
            person_toolbar, text="Mark Selected as Unpaid",
            command=self.mark_person_unpaid, width=185,
            fg_color="#A33B3B", hover_color="#812D2D",
        ).pack(side="right", padx=(6, 0))
        ctk.CTkButton(
            person_toolbar, text="Mark Selected as Paid",
            command=self.mark_person_paid, width=175,
        ).pack(side="right")

        self.person_stats_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.person_stats_frame.pack(fill="x", padx=20, pady=(0, 7))
        for column in range(5):
            self.person_stats_frame.grid_columnconfigure(column, weight=1)
        self.person_stat_values = {}
        stats = (
            ("students", "APPROVED STUDENTS"),
            ("staff", "APPROVED STAFF"),
            ("total", "TOTAL DUE"),
            ("paid", "TOTAL PAID"),
            ("balance", "OUTSTANDING BALANCE"),
        )
        for column, (key, label) in enumerate(stats):
            card = ctk.CTkFrame(
                self.person_stats_frame, border_width=1, corner_radius=8,
                border_color=("#9AA9BA", "#64748B"),
                fg_color=("#FFFFFF", "#1F2937"),
            )
            card.grid(row=0, column=column, sticky="ew", padx=3)
            ctk.CTkLabel(
                card, text=label, font=ctk.CTkFont(size=9, weight="bold"),
                text_color=("gray40", "gray70"),
            ).pack(anchor="w", padx=9, pady=(7, 1))
            value = ctk.CTkLabel(
                card, text="0", font=ctk.CTkFont(size=14, weight="bold"),
                text_color=("#17243A", "#F8FAFC"),
            )
            value.pack(anchor="w", padx=9, pady=(0, 7))
            self.person_stat_values[key] = value

        person_frame = ctk.CTkFrame(self)
        person_frame.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        columns = ("id_label", "name", "college", "gender", "sports", "games", "amount", "status")
        self.person_table = ttk.Treeview(
            person_frame, columns=columns, show="headings",
            selectmode="extended", height=9,
        )
        for key, label, width in (
            ("id_label", "PIN / Staff ID", 130), ("name", "Name", 170),
            ("college", "College", 220), ("gender", "Gender", 90),
            ("sports", "Sports", 145), ("games", "Games", 145),
            ("amount", "Amount (₹)", 100), ("status", "Payment", 90),
        ):
            self.person_table.heading(key, text=label)
            self.person_table.column(key, width=width, minwidth=65)
        person_vertical = ttk.Scrollbar(person_frame, orient="vertical", command=self.person_table.yview)
        person_horizontal = ttk.Scrollbar(person_frame, orient="horizontal", command=self.person_table.xview)
        self.person_table.configure(
            yscrollcommand=person_vertical.set,
            xscrollcommand=person_horizontal.set,
        )
        self.person_table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=(8, 0))
        person_vertical.pack(side="right", fill="y", padx=(0, 8), pady=(8, 0))
        person_horizontal.pack(side="bottom", fill="x", padx=8, pady=(0, 8))

    def _load_person_rows(self, college_id):
        level = self.level_var.get().upper()
        all_colleges = college_id is None
        with get_connection() as connection:
            level_row = connection.execute("SELECT id FROM competition_levels WHERE code=?", (level,)).fetchone()
            if level_row is None:
                raise ValueError("Competition level is not configured.")
            level_id = int(level_row["id"])
            student_rate = int(connection.execute("SELECT amount_paise FROM fee_rules WHERE charge_code=?", (f"STUDENT_{level}",)).fetchone()["amount_paise"])
            faculty_rate = int(connection.execute("SELECT amount_paise FROM fee_rules WHERE charge_code='FACULTY_EVENT'").fetchone()["amount_paise"])
            students = connection.execute(
                """SELECT s.id, s.college_id, s.pin_number AS person_code, s.participant_name AS person_name,
                          s.mobile, s.gender, COALESCE(c.name, 'College record unavailable') AS college_name,
                          GROUP_CONCAT(DISTINCT
                            CASE WHEN lower(COALESCE(e.sport_type, ''))='athletics'
                                 OR lower(p.source_event_name) LIKE 'sports:%'
                                 THEN COALESCE(e.event_name, trim(substr(p.source_event_name, instr(p.source_event_name, ':') + 1)))
                            END
                          ) AS sports,
                          GROUP_CONCAT(DISTINCT
                            CASE WHEN lower(COALESCE(e.sport_type, ''))='games'
                                 OR lower(p.source_event_name) LIKE 'games:%'
                                 THEN COALESCE(e.event_name, trim(substr(p.source_event_name, instr(p.source_event_name, ':') + 1)))
                            END
                          ) AS games
                   FROM students s LEFT JOIN colleges c ON c.id=s.college_id
                   LEFT JOIN participant_event_preferences p ON p.student_id=s.id
                   LEFT JOIN events e ON e.id=p.event_id
                   WHERE (? IS NULL OR s.college_id=?) AND s.is_active=1 AND s.approval_status='APPROVED'
                   GROUP BY s.id ORDER BY s.participant_name COLLATE NOCASE""",
                (college_id, college_id),
            ).fetchall()
            staff = connection.execute(
                """SELECT f.id, f.college_id, COALESCE(f.staff_code, 'STAFF-' || f.id) AS person_code,
                          f.full_name AS person_name, f.mobile, f.gender, COALESCE(c.name, 'College record unavailable') AS college_name,
                          COUNT(a.id) AS event_count, GROUP_CONCAT(e.event_name, ', ') AS games
                   FROM staff_members f LEFT JOIN colleges c ON c.id=f.college_id
                   LEFT JOIN staff_event_assignments a ON a.staff_id=f.id AND a.competition_level_id=?
                   LEFT JOIN staff_events e ON e.id=a.staff_event_id
                   WHERE (? IS NULL OR f.college_id=?) AND f.is_active=1 AND f.approval_status='APPROVED'
                     AND f.staff_category='PARTICIPATING_FACULTY'
                   GROUP BY f.id ORDER BY f.full_name COLLATE NOCASE""",
                (level_id, college_id, college_id),
            ).fetchall()
            payment_rows = connection.execute(
                """SELECT notes, COALESCE(SUM(amount_paise), 0) AS paid_paise
                   FROM payment_records
                   WHERE (? IS NULL OR college_id=?) AND level_code=? AND notes LIKE 'PERSON_PAYMENT|%' AND COALESCE(is_voided,0)=0
                   GROUP BY notes""",
                (college_id, college_id, level),
            ).fetchall()
        paid_markers = {row["notes"]: int(row["paid_paise"]) for row in payment_rows}
        people = []
        for row in students:
            marker = f"PERSON_PAYMENT|STUDENT|{int(row['id'])}|{level}"
            paid_amount = paid_markers.get(marker, 0)
            people.append({
                "iid": f"STUDENT-{row['id']}", "college_id": int(row["college_id"]), "charge": f"STUDENT_{level}",
                "code": row["person_code"], "name": row["person_name"],
                "college": row["college_name"], "gender": row["gender"] or "",
                "sports": row["sports"] or "—", "games": row["games"] or "—",
                "fee_amount": student_rate, "paid_amount": paid_amount,
                "amount": max(student_rate - paid_amount, 0),
                "marker": marker, "paid": paid_amount >= student_rate,
            })
        for row in staff:
            marker = f"PERSON_PAYMENT|STAFF|{int(row['id'])}|{level}"
            fee_amount = faculty_rate if int(row["event_count"]) > 0 else 0
            paid_amount = paid_markers.get(marker, 0)
            people.append({
                "iid": f"STAFF-{row['id']}", "college_id": int(row["college_id"]), "charge": "FACULTY_EVENT",
                "code": row["person_code"], "name": row["person_name"],
                "college": row["college_name"], "mobile": row["mobile"] or "",
                "sports": "—", "games": row["games"] or "—",
                "fee_amount": fee_amount, "paid_amount": paid_amount,
                "amount": max(fee_amount - paid_amount, 0),
                "marker": marker, "paid": paid_amount >= fee_amount,
            })
        self.person_records = {person["iid"]: person for person in people}
        self.person_table.delete(*self.person_table.get_children())
        for person in people:
            self.person_table.insert("", "end", iid=person["iid"], values=(
                person["code"], person["name"], person["college"], person["gender"],
                person["sports"], person["games"], f"{person['amount'] / 100:,.2f}",
                "NO EVENT" if int(person["fee_amount"]) == 0 else "PAID" if person["paid"] else "UNPAID",
            ))
        total = sum(person["fee_amount"] for person in people)
        paid = sum(person["paid_amount"] for person in people)
        student_count = sum(1 for person in people if person["iid"].startswith("STUDENT-"))
        staff_count = sum(1 for person in people if person["iid"].startswith("STAFF-"))
        self.person_stat_values["students"].configure(text=str(student_count))
        self.person_stat_values["staff"].configure(text=str(staff_count))
        self.person_stat_values["total"].configure(text=f"₹{total / 100:,.2f}")
        self.person_stat_values["paid"].configure(text=f"₹{paid / 100:,.2f}")
        self.person_stat_values["balance"].configure(
            text=f"₹{max(total - paid, 0) / 100:,.2f}",
            text_color=("#B42318", "#FCA5A5") if total > paid else ("#167344", "#86EFAC"),
        )

    def select_all_people(self):
        self.person_table.selection_set(self.person_table.get_children())

    def mark_person_paid(self):
        selected = self.person_table.selection()
        if not selected:
            messagebox.showwarning("Select people", "Select one or more approved students or staff first.", parent=self)
            return
        people = [self.person_records[item] for item in selected if item in self.person_records]
        unpaid = [person for person in people if not person["paid"] and int(person["amount"]) > 0]
        if not unpaid:
            messagebox.showinfo("Nothing to pay", "All selected people are already paid or have no payable amount.", parent=self)
            return
        total_paise = sum(int(person["amount"]) for person in unpaid)
        preview = "\n".join(f'{person["name"]} ({person["code"]}): ₹{person["amount"] / 100:,.2f}' for person in unpaid[:12])
        if len(unpaid) > 12:
            preview += f"\n…and {len(unpaid) - 12} more"
        if not messagebox.askyesno(
            "Confirm selected payments",
            f"Record full payment for {len(unpaid)} selected person(s)?\nTotal: ₹{total_paise / 100:,.2f}\n\n{preview}",
            parent=self,
        ):
            return
        recorded, failed = 0, []
        try:
            with get_connection() as connection:
                service = PaymentService(connection)
                for person in unpaid:
                    try:
                        service.record_payment(
                            college_id=person["college_id"], charge_code=person["charge"],
                            level_code=self.level_var.get().upper(),
                            amount=person["amount"] / 100, payment_method="UPI",
                            notes=person["marker"],
                        )
                        recorded += 1
                    except Exception as exc:
                        failed.append(f'{person["code"]}: {exc}')
            self.calculate()
            summary = f"Payments recorded: {recorded}\nTotal collected: ₹{sum(int(p['amount']) for p in unpaid if p['code'] not in {x.split(':',1)[0] for x in failed}) / 100:,.2f}"
            if failed:
                summary += "\n\nFailed:\n" + "\n".join(failed[:12])
            messagebox.showinfo("Payment result", summary, parent=self)
        except Exception as exc:
            messagebox.showerror("Payment not recorded", str(exc), parent=self)

    def mark_person_unpaid(self):
        selected = self.person_table.selection()
        if not selected:
            messagebox.showwarning("Select people", "Select one or more paid people first.", parent=self)
            return
        people = [self.person_records[item] for item in selected if item in self.person_records]
        paid = [person for person in people if person["paid"]]
        if not paid:
            messagebox.showinfo("Nothing to change", "The selected people are already unpaid.", parent=self)
            return
        if not messagebox.askyesno("Confirm unpaid status", f"Mark {len(paid)} selected person(s) as unpaid? Their receipt records will remain in history but be voided.", parent=self):
            return
        try:
            changed = 0
            with get_connection() as connection:
                service = PaymentService(connection)
                for person in paid:
                    changed += service.mark_person_unpaid(person["college_id"], person["marker"])
            self.calculate()
            messagebox.showinfo("Payment status updated", f"Marked {len(paid)} person(s) as unpaid. {changed} payment record(s) were retained as voided history.", parent=self)
        except Exception as exc:
            messagebox.showerror("Could not update payment status", str(exc), parent=self)

    def open_payment_dialog(self):
        college_id = self.college_options.get(self.college_var.get())
        if college_id is None:
            messagebox.showwarning("Choose a specific college", "Manual college-level payments require selecting one college. Individual selected-person payments work with All Colleges.", parent=self)
            return
        dialog = ctk.CTkToplevel(self)
        dialog.title("Record College Payment")
        fit_window(dialog, 440, 430, 380, 340)
        dialog.transient(self)
        dialog.grab_set()
        ctk.CTkLabel(dialog, text="Record Fee Payment", font=ctk.CTkFont(size=21, weight="bold")).pack(anchor="w", padx=20, pady=(18, 12))
        charge_labels = {
            "Student participation fee": "STUDENT_" + self.level_var.get().upper(),
            "Participating faculty participation fee": "FACULTY_EVENT",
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
                    f'Receipt: {receipt["receipt_number"]}\nAmount: ₹{receipt["amount"]:,.2f}',
                    parent=self,
                )
                self.calculate()
            except Exception as exc:
                messagebox.showerror("Payment not recorded", str(exc), parent=dialog)

        ctk.CTkButton(dialog, text="Save Payment & Generate Receipt", command=save, width=390).pack(padx=20, pady=(0, 18))

    def calculate(self):
        if not getattr(self, "_ui_ready", False) or not hasattr(self, "person_table"):
            if self.winfo_exists():
                self.after_idle(self.calculate)
            return
        college_id = self.college_options.get(self.college_var.get())
        try:
            with get_connection() as connection:
                calculator = FeeCalculationService(connection)
                selected_ids = (
                    [int(row["id"]) for row in self.colleges]
                    if college_id is None else [int(college_id)]
                )
                results = [
                    calculator.calculate_college(
                        college_id=selected_id, competition_level=self.level_var.get(),
                    )
                    for selected_id in selected_ids
                ]
            self._load_person_rows(college_id)

            participant_count = sum(result["participant_count"] for result in results)
            faculty_count = sum(result["faculty_event_count"] for result in results)
            student_amounts = []
            faculty_amounts = []
            for result in results:
                lines = {line["description"]: line for line in result["lines"]}
                student_amounts.append(lines.get("Student participation fee", {}).get("amount"))
                faculty_amounts.append(lines.get("Participating faculty participation fee", {}).get("amount"))
            def total_amount(values):
                return None if any(value is None for value in values) else sum(values)
            money = lambda value: "Needs input" if value is None else f"₹{value:,.2f}"
            self.fee_card_values["participants"].configure(text=str(participant_count))
            self.fee_card_values["faculty"].configure(text=str(faculty_count))
            self.fee_card_values["student_fee"].configure(text=money(total_amount(student_amounts)))
            self.fee_card_values["faculty_fee"].configure(text=money(total_amount(faculty_amounts)))

        except Exception as exc:
            messagebox.showerror("Fee calculation failed", str(exc), parent=self)


class PaymentManagementWindow(WorkspaceWindow):
    """Records college fee payments and displays balances and receipt history."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Fee Collection & Receipts")
        fit_window(self, 1180, 760, 820, 580, maximize=True)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {
            f'{row["college_code"]} · {row["name"]}': row["id"] for row in self.colleges
        }
        self.charge_options = {
            "Student participation fee": "STUDENT",
            "Participating faculty participation fee (one-time per staff)": "FACULTY_EVENT",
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

        ctk.CTkButton(toolbar, text="Export Selected Receipt PDF", command=self.export_selected_receipt_pdf, width=195).pack(side="left", padx=5)
        ctk.CTkButton(toolbar, text="Export College Receipts PDF", command=self.export_college_receipts_pdf, width=185).pack(side="left", padx=5)
        ctk.CTkButton(toolbar, text="Export All Colleges PDF", command=self.export_all_receipts_pdf, width=170).pack(side="left", padx=5)
        ctk.CTkButton(toolbar, text="Verify Receipt", command=self.open_receipt_verification, width=125).pack(side="left", padx=5)
        ctk.CTkButton(toolbar, text="Export Receipt History CSV", command=self.export_payment_history, width=190).pack(side="left", padx=5)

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
                    row["payment_method"] + (" · VOID" if row.get("is_voided") else ""), f'{row["amount_paise"] / 100:,.2f}',
                    row["reference_number"] or "",
                ))
        except Exception as exc:
            messagebox.showerror("Payment summary failed", str(exc), parent=self)

    def export_selected_receipt_pdf(self):
        selected = self.receipt_table.selection()
        if not selected:
            messagebox.showwarning("Select receipt", "Select a receipt from the history table first.", parent=self)
            return
        college_id = self._selected_college_id()
        try:
            with get_connection() as connection:
                rows = PaymentService(connection).list_payments(college_id=college_id, competition_level=self.level_var.get())
                payment = next((row for row in rows if str(row["id"]) == str(selected[0])), None)
                if payment is None:
                    raise ValueError("The selected receipt could not be found. Refresh the history and try again.")
                destination = filedialog.asksaveasfilename(parent=self, title="Export selected receipt", defaultextension=".pdf", filetypes=[("PDF files", "*.pdf")], initialfile=f"{payment['receipt_number']}.pdf")
                if not destination:
                    return
                PaymentReceiptPDFService.export(connection, [payment], destination)
            messagebox.showinfo("Receipt exported", f"Receipt {payment['receipt_number']} exported to:\n{destination}", parent=self)
        except Exception as exc:
            messagebox.showerror("Receipt export failed", str(exc), parent=self)

    def export_college_receipts_pdf(self):
        college_id = self._selected_college_id()
        if college_id is None:
            messagebox.showwarning("Select college", "Select a college first.", parent=self)
            return
        destination = filedialog.asksaveasfilename(parent=self, title="Export college receipts", defaultextension=".pdf", filetypes=[("PDF files", "*.pdf")], initialfile="IPSGM_College_Receipts.pdf")
        if not destination:
            return
        try:
            with get_connection() as connection:
                rows = PaymentService(connection).list_payments(college_id=college_id, competition_level=self.level_var.get())
                count = PaymentReceiptPDFService.export(connection, rows, destination)
            messagebox.showinfo("PDF exported", f"Exported {count} receipt page(s) to:\n{destination}", parent=self)
        except Exception as exc:
            messagebox.showerror("Receipt export failed", str(exc), parent=self)

    def export_all_receipts_pdf(self):
        destination = filedialog.asksaveasfilename(parent=self, title="Export all college receipts", defaultextension=".pdf", filetypes=[("PDF files", "*.pdf")], initialfile="IPSGM_All_Colleges_Receipts.pdf")
        if not destination:
            return
        try:
            with get_connection() as connection:
                rows = PaymentService(connection).list_all_payments()
                count = PaymentReceiptPDFService.export(connection, rows, destination)
            messagebox.showinfo("Combined PDF exported", f"Exported {count} receipt page(s) across all colleges to:\n{destination}", parent=self)
        except Exception as exc:
            messagebox.showerror("Combined export failed", str(exc), parent=self)

    def open_receipt_verification(self):
        dialog = ctk.CTkToplevel(self)
        dialog.title("Receipt Verification")
        fit_window(dialog, 560, 390, 480, 340)
        dialog.transient(self)
        dialog.grab_set()
        ctk.CTkLabel(dialog, text="Verify Payment Receipt", font=ctk.CTkFont(size=21, weight="bold")).pack(anchor="w", padx=20, pady=(18, 8))
        ctk.CTkLabel(dialog, text="Enter the exact receipt number printed on the PDF.").pack(anchor="w", padx=20, pady=(0, 8))
        receipt_entry = ctk.CTkEntry(dialog, placeholder_text="IPSGM-XXXXXXXXXXXX", width=510)
        receipt_entry.pack(padx=20, pady=(0, 12))
        result_box = ctk.CTkFrame(dialog, corner_radius=8)
        result_box.pack(fill="both", expand=True, padx=20, pady=(0, 16))
        result_label = ctk.CTkLabel(result_box, text="Receipt details will appear here.", justify="left", anchor="w")
        result_label.pack(fill="both", expand=True, padx=16, pady=14)

        def verify():
            try:
                with get_connection() as connection:
                    row = PaymentService(connection).get_receipt(receipt_entry.get())
                if row is None:
                    result_label.configure(text="INVALID RECEIPT\nNo matching receipt number exists in this database.", text_color="#DC2626")
                    return
                status = "VOIDED / NOT VALID" if row.get("is_voided") else "VALID RECEIPT"
                result_label.configure(text=(f"Status: {status}\n\nReceipt number: {row['receipt_number']}\nCollege name: {row['college_name']}\nCollege code: {row['college_code']}\nPayment date: {row['paid_on']}\nAmount: ₹{row['amount_paise']/100:,.2f}\nCharge: {row['charge_description']}\nMethod: {row['payment_method']}\nReference: {row.get('reference_number') or '—'}"), text_color="#DC2626" if row.get("is_voided") else "#16834A")
            except Exception as exc:
                messagebox.showerror("Verification failed", str(exc), parent=dialog)

        ctk.CTkButton(dialog, text="Verify Receipt Number", command=verify, width=510).pack(padx=20, pady=(0, 16))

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
                    "Reference Number", "Status", "Notes",
                ])
                for row in rows:
                    writer.writerow([
                        row["receipt_number"], row["college_name"],
                        row["charge_description"], row["level_code"] or "ONE-TIME",
                        f"{row['amount_paise'] / 100:.2f}", row["paid_on"],
                        row["payment_method"], row["reference_number"] or "",
                        "VOIDED" if row.get("is_voided") else "VALID", row["notes"] or "",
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
    """Manage host-college room inventory and participating-college allocations."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Room Allocation")
        fit_window(self, 1160, 820, 850, 620, maximize=True)
        # Provision the host institution automatically; users should not
        # need to create their own college as a participant before adding rooms.
        with get_connection() as connection:
            self.host_college_id = ensure_default_host_college(connection)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {
            "All Colleges": None,
            **{
                f'{row["college_code"]} · {row["name"]}': int(row["id"])
                for row in self.colleges
                if int(row["id"]) != self.host_college_id
            },
        }
        # Keep the bulk-allocation choice explicit and first in the selector.
        self.college_option_values = ["All Colleges"] + [
            name for name in self.college_options if name != "All Colleges"
        ]
        self._build()
        self.refresh_allocations()

    def _build(self):
        ctk.CTkLabel(
            self, text="Room Allocation & Inventory",
            font=ctk.CTkFont(size=24, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(16, 4))
        ctk.CTkButton(
            self, text="College Allocation Overview",
            command=self.open_college_overview, width=220,
        ).pack(anchor="e", padx=20, pady=(0, 8))

        room_form = ctk.CTkFrame(self, border_width=1)
        room_form.pack(fill="x", padx=20, pady=(6, 8))
        self.room_number_entry = ctk.CTkEntry(room_form, placeholder_text="Room number", width=170)
        self.capacity_entry = ctk.CTkEntry(room_form, placeholder_text="Total participant capacity", width=130)
        ctk.CTkLabel(room_form, text="Add room to host college").grid(
            row=0, column=0, columnspan=4, padx=10, pady=(8, 2), sticky="w"
        )
        ctk.CTkLabel(room_form, text="Host college").grid(row=1, column=0, padx=8, sticky="w")
        ctk.CTkLabel(room_form, text="Room number").grid(row=1, column=1, padx=8, sticky="w")
        ctk.CTkLabel(room_form, text="Total Capacity (Students + Staff)").grid(row=1, column=2, padx=8, sticky="w")
        ctk.CTkLabel(
            room_form, text="Andhra Polytechnic, Kakinada", width=280,
            anchor="w", font=ctk.CTkFont(weight="bold"),
        ).grid(row=2, column=0, padx=8, pady=(2, 10), sticky="w")
        self.room_number_entry.grid(row=2, column=1, padx=8, pady=(2, 10), sticky="w")
        self.capacity_entry.grid(row=2, column=2, padx=8, pady=(2, 10), sticky="w")
        ctk.CTkButton(
            room_form, text="Add Room", command=self.add_room, width=110,
        ).grid(row=2, column=3, padx=8, pady=(2, 10))
        ctk.CTkButton(
            room_form, text="Edit Selected Room", command=self.edit_selected_room,
            width=160, fg_color="#53657D",
        ).grid(row=2, column=4, padx=8, pady=(2, 10))

        inventory_frame = ctk.CTkFrame(self)
        inventory_frame.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        ctk.CTkLabel(
            inventory_frame, text="Registered Rooms · Select a room to edit",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).pack(anchor="w", padx=10, pady=(8, 4))
        self.room_table = ttk.Treeview(
            inventory_frame,
            columns=("room", "host", "capacity", "allocated", "allocations"),
            show="headings", selectmode="browse", height=5,
        )
        for key, label, width in (
            ("room", "Room Number", 150), ("host", "Host College", 300),
            ("capacity", "Total Capacity (Students + Staff)", 130),
            ("allocated", "Allocated Participants", 150), ("allocations", "College Allocations", 150),
        ):
            self.room_table.heading(key, text=label)
            self.room_table.column(key, width=width, minwidth=70)
        room_scroll = ttk.Scrollbar(inventory_frame, orient="vertical", command=self.room_table.yview)
        self.room_table.configure(yscrollcommand=room_scroll.set)
        self.room_table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=(0, 8))
        room_scroll.pack(side="right", fill="y", padx=(0, 8), pady=(0, 8))
        _add_horizontal_scrollbar(self.room_table, inventory_frame)
        self.room_table.bind("<Double-1>", lambda _event: self.edit_selected_room())

        allocate = ctk.CTkFrame(self, border_width=1)
        allocate.pack(fill="x", padx=20, pady=(0, 8))
        self.participant_college_var = tk.StringVar(value=next((name for name in self.college_option_values if name != "All Colleges"), "All Colleges"))
        self.level_var = tk.StringVar(value="Regional")
        self.allocation_mode_var = tk.StringVar(value="Mixed")
        ctk.CTkLabel(
            allocate, text="Allocate active students + staff for a participating college",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).grid(row=0, column=0, columnspan=4, padx=10, pady=(8, 2), sticky="w")
        ctk.CTkLabel(allocate, text="Participating college").grid(row=1, column=0, padx=8, sticky="w")
        ctk.CTkLabel(allocate, text="Competition level").grid(row=1, column=1, padx=8, sticky="w")
        ctk.CTkLabel(allocate, text="Allocation mode").grid(row=1, column=2, padx=8, sticky="w")
        ctk.CTkOptionMenu(
            allocate, values=self.college_option_values or ["No colleges"],
            variable=self.participant_college_var, width=300,
            state="normal" if self.college_options else "disabled",
        ).grid(row=2, column=0, padx=8, pady=(2, 10), sticky="w")
        ctk.CTkOptionMenu(
            allocate, values=["Regional", "State"], variable=self.level_var, width=130,
        ).grid(row=2, column=1, padx=8, pady=(2, 10), sticky="w")
        ctk.CTkOptionMenu(
            allocate, values=["Mixed", "Separate"], variable=self.allocation_mode_var,
            width=130,
        ).grid(row=2, column=2, padx=8, pady=(2, 10))
        ctk.CTkButton(
            allocate, text="Allocate Automatically",
            command=self.allocate_college, width=190,
        ).grid(row=2, column=3, padx=6, pady=(2, 10))
        ctk.CTkButton(
            allocate, text="Reallocate",
            command=self.reallocate_college, width=120, fg_color="#A66A22",
        ).grid(row=2, column=4, padx=6, pady=(2, 10))
        ctk.CTkButton(
            allocate, text="Manual Room Allocation",
            command=self.open_manual_allocation, width=190, fg_color="#53657D",
        ).grid(row=2, column=5, padx=6, pady=(2, 10))

        allocations_frame = ctk.CTkFrame(self)
        allocations_frame.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        ctk.CTkLabel(
            allocations_frame, text="College Room Assignments · Room numbers are shown for every allocation",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=10, pady=(8, 4))
        ctk.CTkButton(
            allocations_frame, text="Export Room Allocations to Excel",
            command=self.export_allocations, width=230,
        ).pack(anchor="e", padx=10, pady=(0, 6))
        self.table = ttk.Treeview(
            allocations_frame,
            columns=("room", "type", "host", "college", "level", "allocated", "capacity"),
            show="headings", height=6,
        )
        for key, label, width in (
            ("room", "Room Number", 110), ("type", "Room Type", 90), ("host", "Host College", 190),
            ("college", "Allocated College", 240), ("level", "Level", 90),
            ("allocated", "Allocated Participants", 150),
            ("capacity", "Total Capacity (Students + Staff)", 140),
        ):
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=70)
        scroll = ttk.Scrollbar(allocations_frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=(0, 8))
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=(0, 8))
        _add_horizontal_scrollbar(self.table, allocations_frame)

    def open_college_overview(self):
        CollegeRoomOverviewWindow(self)


    def add_room(self):
        host_id = self.host_college_id
        if host_id is None:
            messagebox.showerror("Host college not found", "Add exactly one active college named Andhra Polytechnic, Kakinada before creating room inventory.", parent=self)
            return
        try:
            with get_connection() as connection:
                RoomAllocationService(connection).create_room(
                    host_college_id=host_id,
                    room_number=self.room_number_entry.get(),
                    student_capacity=int(self.capacity_entry.get()),
                )
            self.room_number_entry.delete(0, "end")
            self.capacity_entry.delete(0, "end")
            self.refresh_allocations()
        except Exception as exc:
            messagebox.showerror("Room creation failed", str(exc), parent=self)

    def edit_selected_room(self):
        selection = self.room_table.selection()
        if not selection:
            messagebox.showwarning(
                "Select a room", "Select a registered room from the Room Inventory table first.",
                parent=self,
            )
            return
        room_id = int(selection[0])
        values = self.room_table.item(selection[0], "values")
        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Edit Room · {values[0]}")
        fit_window(dialog, 440, 310, 380, 280)
        dialog.transient(self)
        dialog.grab_set()
        ctk.CTkLabel(
            dialog, text="Edit Room Details",
            font=ctk.CTkFont(size=21, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(18, 12))
        ctk.CTkLabel(dialog, text="Room number").pack(anchor="w", padx=20)
        number_entry = ctk.CTkEntry(dialog, width=390)
        number_entry.pack(padx=20, pady=(3, 10))
        number_entry.insert(0, str(values[0]))
        ctk.CTkLabel(dialog, text="Total participant capacity").pack(anchor="w", padx=20)
        capacity_entry = ctk.CTkEntry(dialog, width=390)
        capacity_entry.pack(padx=20, pady=(3, 10))
        capacity_entry.insert(0, str(values[2]))

        def save():
            try:
                new_number = number_entry.get()
                new_capacity = int(capacity_entry.get())
                with get_connection() as connection:
                    service = RoomAllocationService(connection)
                    affected = connection.execute(
                        """SELECT a.participant_college_id, cl.code AS level_code,
                                  c.name AS college_name,
                                  GROUP_CONCAT(DISTINCT r.room_type) AS room_types
                           FROM room_allocations a
                           JOIN accommodation_rooms r ON r.id=a.room_id
                           JOIN competition_levels cl ON cl.id=a.competition_level_id
                           JOIN colleges c ON c.id=a.participant_college_id
                           WHERE a.room_id=?
                           GROUP BY a.participant_college_id, cl.code, c.name
                           ORDER BY cl.code, c.name""",
                        (room_id,),
                    ).fetchall()
                    if affected:
                        college_names = sorted({str(row["college_name"]) for row in affected})
                        if not messagebox.askyesno(
                            "Reallocate room assignments?",
                            f"This room is currently allocated to {len(college_names)} college(s). "
                            "Saving these changes will reallocate the affected colleges for the "
                            "relevant competition levels. Existing room assignments for those "
                            "colleges and levels will be replaced. Continue?",
                            parent=dialog,
                        ):
                            return
                    service.update_room(
                        room_id, room_number=new_number,
                        student_capacity=new_capacity,
                        allow_reallocation=bool(affected),
                    )
                    for row in affected:
                        room_types = {
                            value.strip().upper()
                            for value in str(row["room_types"] or "MIXED").split(",")
                        }
                        allocation_mode = "SEPARATE" if room_types & {"STUDENT", "STAFF"} else "MIXED"
                        service.reallocate_college(
                            host_college_id=self.host_college_id,
                            participant_college_id=int(row["participant_college_id"]),
                            competition_level=str(row["level_code"]),
                            allocation_mode=allocation_mode,
                        )
                dialog.destroy()
                self.refresh_allocations()
                messagebox.showinfo(
                    "Room updated",
                    "Room details were updated." + (
                        " Affected college allocations were rebuilt successfully."
                        if affected else ""
                    ),
                    parent=self,
                )
            except Exception as exc:
                messagebox.showerror("Room update failed", str(exc), parent=dialog)

        ctk.CTkButton(dialog, text="Save Room Changes", command=save, width=390).pack(
            padx=20, pady=(0, 18)
        )

    def allocate_college(self):
        host_id = self.host_college_id
        selected_name = self.participant_college_var.get()
        participant_id = self.college_options.get(selected_name)
        if host_id is None or selected_name not in self.college_options:
            messagebox.showwarning("Select a participating college", "Select a college or All Colleges. Andhra Polytechnic, Kakinada is already set as the host.", parent=self)
            return
        try:
            with get_connection() as connection:
                service = RoomAllocationService(connection)
                targets = (
                    [(row["name"], int(row["id"])) for row in self.colleges if int(row["id"]) != host_id]
                    if selected_name == "All Colleges" else [(selected_name, participant_id)]
                )
                outcomes = [(name, service.allocate_college(
                    host_college_id=host_id, participant_college_id=college_id,
                    competition_level=self.level_var.get(),
                    allocation_mode=self.allocation_mode_var.get().upper(),
                )) for name, college_id in targets]
            self.refresh_allocations()
            if len(outcomes) == 1:
                name, outcome = outcomes[0]
                summary = (f"{name}\\nActive students: {outcome['student_count']}\\n"
                    f"Active staff: {outcome['staff_count']}\\nTotal participants: {outcome['required_participants']}\\n"
                    f"Allocated: {outcome['total_allocated_students']}\\nRemaining: {outcome['remaining_students']}")
            else:
                summary = (f"Colleges processed: {len(outcomes)}\\n"
                    f"Participants: {sum(x['required_participants'] for _, x in outcomes)}\\n"
                    f"Allocated: {sum(x['total_allocated_students'] for _, x in outcomes)}\\n"
                    f"Remaining: {sum(x['remaining_students'] for _, x in outcomes)}\\n\\n" +
                    "\\n".join(f"{name}: {x['total_allocated_students']}/{x['required_participants']}" for name, x in outcomes))
            messagebox.showinfo("Allocation complete", summary, parent=self)
        except Exception as exc:
            messagebox.showerror("Room allocation failed", str(exc), parent=self)

    def reallocate_college(self):
        selected_name = self.participant_college_var.get()
        participant_id = self.college_options.get(selected_name)
        if self.host_college_id is None or selected_name not in self.college_options:
            messagebox.showwarning("Select a college", "Select a college or All Colleges first.", parent=self)
            return
        level = self.level_var.get()
        scope = "all participating colleges" if selected_name == "All Colleges" else selected_name
        if not messagebox.askyesno("Confirm reallocation",
            f"This will remove the existing {level} room assignments for {scope} and allocate them again. Continue?",
            parent=self):
            return
        try:
            with get_connection() as connection:
                service = RoomAllocationService(connection)
                targets = (
                    [(row["name"], int(row["id"])) for row in self.colleges if int(row["id"]) != self.host_college_id]
                    if selected_name == "All Colleges" else [(selected_name, participant_id)]
                )
                outcomes = [(name, service.reallocate_college(
                    host_college_id=self.host_college_id, participant_college_id=college_id,
                    competition_level=level, allocation_mode=self.allocation_mode_var.get().upper(),
                )) for name, college_id in targets]
            self.refresh_allocations()
            summary = "\\n".join(
                f"{name}: {outcome['total_allocated_students']}/{outcome['required_participants']} allocated"
                for name, outcome in outcomes
            )
            messagebox.showinfo("Reallocation complete", summary, parent=self)
        except Exception as exc:
            messagebox.showerror("Reallocation failed", str(exc), parent=self)

    def open_manual_allocation(self):
        participant_id = self.college_options.get(self.participant_college_var.get())
        if participant_id is None:
            messagebox.showwarning("Select a college", "Select a participating college first.", parent=self)
            return
        with get_connection() as connection:
            rooms = [dict(row) for row in RoomAllocationService(connection).list_rooms()]
        if not rooms:
            messagebox.showwarning("No rooms available", "Add room inventory before allocating participants.", parent=self)
            return
        dialog = ctk.CTkToplevel(self)
        dialog.title("Manual Room Allocation")
        fit_window(dialog, 480, 390, 420, 350)
        dialog.transient(self)
        dialog.grab_set()
        ctk.CTkLabel(
            dialog, text="Manually Assign Participants to a Room",
            font=ctk.CTkFont(size=20, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(18, 12))
        ctk.CTkLabel(dialog, text=f"College: {self.participant_college_var.get()}").pack(anchor="w", padx=20, pady=(0, 8))
        ctk.CTkLabel(dialog, text=f"Competition level: {self.level_var.get()}").pack(anchor="w", padx=20, pady=(0, 8))
        room_options = {
            f"{row['room_number']} · {row['host_college']} · {row['student_capacity']} capacity": int(row["id"])
            for row in rooms
        }
        room_var = tk.StringVar(value=next(iter(room_options)))
        ctk.CTkLabel(dialog, text="Room").pack(anchor="w", padx=20)
        ctk.CTkOptionMenu(
            dialog, values=list(room_options), variable=room_var, width=430,
        ).pack(padx=20, pady=(3, 12))
        ctk.CTkLabel(dialog, text="Number of participants (students + staff)").pack(anchor="w", padx=20)
        amount_entry = ctk.CTkEntry(dialog, width=430, placeholder_text="Enter participant count")
        amount_entry.pack(padx=20, pady=(3, 12))
        ctk.CTkLabel(dialog, text="Note (optional)").pack(anchor="w", padx=20)
        note_entry = ctk.CTkEntry(dialog, width=430, placeholder_text="e.g. Manual adjustment")
        note_entry.pack(padx=20, pady=(3, 16))

        def save_manual_allocation():
            try:
                amount = int(amount_entry.get())
                with get_connection() as connection:
                    RoomAllocationService(connection).allocate_room(
                        room_id=room_options[room_var.get()],
                        participant_college_id=participant_id,
                        competition_level=self.level_var.get(),
                        allocated_students=amount,
                        notes=note_entry.get().strip() or "Manual allocation",
                    )
                dialog.destroy()
                self.refresh_allocations()
                messagebox.showinfo("Room assigned", f"{amount} participants assigned to {room_var.get()}.", parent=self)
            except Exception as exc:
                messagebox.showerror("Manual allocation failed", str(exc), parent=dialog)

        ctk.CTkButton(dialog, text="Save Room Allocation", command=save_manual_allocation, width=430).pack(
            padx=20, pady=(0, 18)
        )

    def export_allocations(self):
        try:
            with get_connection() as connection:
                rows = [dict(row) for row in RoomAllocationService(connection).list_allocations()]
            if not rows:
                messagebox.showinfo("Nothing to export", "No room allocations are recorded.", parent=self)
                return
            path = filedialog.asksaveasfilename(
                parent=self, defaultextension=".xlsx",
                filetypes=[("Excel workbook", "*.xlsx")],
                initialfile="IPSGM_Room_Allocations.xlsx")
            if not path:
                return
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Room Allocations"
            sheet.append(["Room", "Room Type", "Host College", "Participant College",
                          "College Code", "Competition Level", "Allocated People",
                          "Room Capacity", "Stay Days", "Notes"])
            for row in rows:
                sheet.append([row["room_number"], row["room_type"], row["host_college"],
                    row["participant_college"], row["college_code"], row["competition_level"],
                    row["allocated_students"], row["student_capacity"], row["stay_days"], row["notes"]])
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for column in sheet.columns:
                letter = column[0].column_letter
                sheet.column_dimensions[letter].width = min(
                    42, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
            workbook.save(path)
            messagebox.showinfo("Export complete", f"Room allocations exported to:\n{path}", parent=self)
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)

    def refresh_allocations(self):
        try:
            with get_connection() as connection:
                service = RoomAllocationService(connection)
                rows = service.list_allocations()
                rooms = service.list_rooms()
            self.room_table.delete(*self.room_table.get_children())
            for room in rooms:
                self.room_table.insert(
                    "", "end", iid=str(room["id"]),
                    values=(
                        room["room_number"], room["host_college"],
                        room["student_capacity"], room["allocated_students"], room["allocation_count"],
                    ),
                )
            self.table.delete(*self.table.get_children())
            for row in rows:
                self.table.insert(
                    "", "end", iid=str(row["id"]),
                    values=(
                        row["room_number"], row["room_type"], row["host_college"],
                        row["participant_college"], row["competition_level"],
                        row["allocated_students"], row["student_capacity"],
                    ),
                )
            self.title(f"Room Allocation · {len(rooms)} registered rooms")
        except Exception as exc:
            messagebox.showerror("Room list failed", str(exc), parent=self)



class CollegeRoomOverviewWindow(WorkspaceWindow):
    """College-first view of room occupancy, capacity and reallocation."""

    def __init__(self, master):
        super().__init__(master)
        self.title("College Room Allocation Overview")
        fit_window(self, 1280, 760, 900, 560, maximize=True)
        self.level_var = tk.StringVar(value="Regional")
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(14, 8))
        ctk.CTkLabel(toolbar, text="College-wise Room Allocation",
                     font=ctk.CTkFont(size=23, weight="bold")).pack(side="left")
        ctk.CTkOptionMenu(toolbar, values=["Regional", "State"],
                          variable=self.level_var,
                          command=lambda _value: self.refresh_rows(),
                          width=130).pack(side="right", padx=(8, 0))
        ctk.CTkButton(toolbar, text="Refresh", command=self.refresh_rows,
                      width=100).pack(side="right")
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=20, pady=(0, 8))
        ctk.CTkButton(actions, text="Reallocate Selected College",
                      command=self.reallocate_selected,
                      fg_color="#A66A22", width=220).pack(side="left")
        ctk.CTkLabel(
            actions,
            text="Double-click a college to inspect its assigned rooms.",
            text_color=("gray40", "gray70"),
        ).pack(side="left", padx=12)
        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 16))
        columns = ("code", "college", "students", "staff", "required", "allocated", "remaining", "rooms")
        self.table = ttk.Treeview(frame, columns=columns, show="headings", selectmode="browse")
        headings = {
            "code": ("Code", 85), "college": ("Participating College", 270),
            "students": ("Students", 90), "staff": ("Staff", 80),
            "required": ("Total People", 100), "allocated": ("Allocated", 100),
            "remaining": ("Not Allocated", 110), "rooms": ("Assigned Rooms", 240),
        }
        for key, (label, width) in headings.items():
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=65, anchor="w")
        y = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        x = ttk.Scrollbar(frame, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        self.table.pack(side="top", fill="both", expand=True, padx=(8, 0), pady=(8, 0))
        y.pack(side="right", fill="y", padx=(0, 8), pady=(8, 0))
        x.pack(side="bottom", fill="x", padx=8, pady=(0, 8))
        self.table.bind("<Double-1>", self.show_selected_rooms)
        self.refresh_rows()

    def refresh_rows(self):
        try:
            with get_connection() as connection:
                rows = connection.execute(
                    """SELECT c.id, c.college_code, c.name,
                              (SELECT COUNT(*) FROM students s
                               WHERE s.college_id=c.id AND s.is_active=1) AS students,
                              (SELECT COUNT(*) FROM staff_members f
                               WHERE f.college_id=c.id AND f.is_active=1) AS staff,
                              COALESCE((
                                SELECT SUM(a.allocated_beds)
                                FROM room_allocations a
                                JOIN competition_levels cl ON cl.id=a.competition_level_id
                                WHERE a.participant_college_id=c.id AND cl.code=?
                              ), 0) AS allocated,
                              COALESCE((
                                SELECT GROUP_CONCAT(r.room_number, ', ')
                                FROM (
                                  SELECT DISTINCT a.room_id
                                  FROM room_allocations a
                                  JOIN competition_levels cl ON cl.id=a.competition_level_id
                                  WHERE a.participant_college_id=c.id AND cl.code=?
                                ) assigned
                                JOIN accommodation_rooms r ON r.id=assigned.room_id
                              ), 'Not allocated') AS rooms
                       FROM colleges c
                       WHERE c.is_active=1 AND upper(c.college_code)<>?
                       ORDER BY c.college_code""",
                    (self.level_var.get().upper(), self.level_var.get().upper(), "HOST-AP-KKD"),
                ).fetchall()
            self.table.delete(*self.table.get_children())
            for row in rows:
                students, staff = int(row["students"]), int(row["staff"])
                required, allocated = students + staff, int(row["allocated"])
                self.table.insert(
                    "", "end", iid=str(row["id"]),
                    values=(row["college_code"], row["name"], students, staff,
                            required, allocated, max(0, required - allocated), row["rooms"]),
                )
            self.title(f"College Room Allocation Overview · {self.level_var.get()}")
        except Exception as exc:
            messagebox.showerror("Overview refresh failed", str(exc), parent=self)

    def _selected_college(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select a college", "Select a college row first.", parent=self)
            return None
        return int(selection[0])

    def reallocate_selected(self):
        college_id = self._selected_college()
        if college_id is None:
            return
        values = self.table.item(str(college_id), "values")
        if not messagebox.askyesno(
            "Confirm reallocation",
            f"Reallocate {values[1]} for {self.level_var.get()}?\n\n"
            "Only this college's assignments at this level will be replaced.",
            icon="warning", parent=self,
        ):
            return
        try:
            with get_connection() as connection:
                outcome = RoomAllocationService(connection).reallocate_college(
                    host_college_id=ensure_default_host_college(connection),
                    participant_college_id=college_id,
                    competition_level=self.level_var.get(),
                    allocation_mode="MIXED",
                )
            self.refresh_rows()
            messagebox.showinfo(
                "Reallocation finished",
                f"College: {values[1]}\nPeople required: {outcome['required_participants']}\n"
                f"Allocated: {outcome['total_allocated_students']}\n"
                f"Still without a room: {outcome['remaining_students']}",
                parent=self,
            )
        except Exception as exc:
            messagebox.showerror("Reallocation failed", str(exc), parent=self)

    def show_selected_rooms(self, _event=None):
        college_id = self._selected_college()
        if college_id is None:
            return
        try:
            with get_connection() as connection:
                rows = connection.execute(
                    """SELECT r.room_number, r.room_type, a.allocated_beds,
                              r.capacity, a.stay_days, a.notes
                       FROM room_allocations a
                       JOIN accommodation_rooms r ON r.id=a.room_id
                       JOIN competition_levels cl ON cl.id=a.competition_level_id
                       WHERE a.participant_college_id=? AND cl.code=?
                       ORDER BY r.room_number""",
                    (college_id, self.level_var.get().upper()),
                ).fetchall()
                college = connection.execute(
                    "SELECT college_code, name FROM colleges WHERE id=?", (college_id,)
                ).fetchone()
            detail = ctk.CTkToplevel(self)
            detail.title(f"Assigned Rooms · {college['name']}")
            fit_window(detail, 760, 430, 560, 340)
            detail.transient(self)
            ctk.CTkLabel(
                detail, text=f"{college['college_code']} · {college['name']}",
                font=ctk.CTkFont(size=19, weight="bold"),
            ).pack(anchor="w", padx=16, pady=(14, 8))
            table = ttk.Treeview(
                detail, columns=("room", "type", "people", "capacity", "days", "notes"),
                show="headings",
            )
            for key, label, width in (
                ("room", "Room", 100), ("type", "Type", 90),
                ("people", "Allocated People", 120), ("capacity", "Capacity", 100),
                ("days", "Stay Days", 90), ("notes", "Notes", 180),
            ):
                table.heading(key, text=label)
                table.column(key, width=width, minwidth=60)
            table.pack(fill="both", expand=True, padx=16, pady=(0, 16))
            for row in rows:
                table.insert("", "end", values=(
                    row["room_number"], row["room_type"], row["allocated_beds"],
                    row["capacity"], row["stay_days"], row["notes"] or "",
                ))
            if not rows:
                table.insert("", "end", values=("No rooms allocated", "", "", "", "", ""))
        except Exception as exc:
            messagebox.showerror("Room details failed", str(exc), parent=self)


class CollegeParticipantsWindow(WorkspaceWindow):
    """Combined searchable student/staff roster for a participating college."""
    def __init__(self, master, college_id: int):
        super().__init__(master)
        self.college_id = int(college_id)
        with get_connection() as connection:
            college = connection.execute("SELECT college_code, name FROM colleges WHERE id=?", (self.college_id,)).fetchone()
        if college is None:
            messagebox.showerror("College not found", "Refresh the college list and try again.", parent=self)
            self.go_back()
            return
        self.title(f'Participants · {college["name"]}')
        fit_window(self, 1420, 820, 900, 580, maximize=True)
        ctk.CTkLabel(self, text=f'{college["college_code"]} · {college["name"]}', font=ctk.CTkFont(size=23, weight="bold")).pack(anchor="w", padx=20, pady=(16, 4))
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 8))
        self.search_entry = ctk.CTkEntry(toolbar, placeholder_text="Search ID, name, gender, room or payment", width=520)
        self.search_entry.pack(side="left", padx=(0, 8))
        self.search_entry.bind("<KeyRelease>", lambda _event: self.refresh_rows())
        ctk.CTkButton(toolbar, text="Export Excel", command=self.export_excel, width=130).pack(side="left")
        self.count_label = ctk.CTkLabel(toolbar, text="0 participants")
        self.count_label.pack(side="right")
        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 16))
        self.columns = ("id", "name", "gender", "room", "regional", "state")
        self.table = ttk.Treeview(frame, columns=self.columns, show="headings")
        headings = {"id":("PIN / CFMS ID",150),"name":("Name",230),"gender":("Gender",90),"room":("Room Numbers",200),"regional":("Regional Payment",140),"state":("State Payment",140)}
        for key,(label,width) in headings.items():
            self.table.heading(key,text=label); self.table.column(key,width=width,minwidth=70,anchor="w")
        y=ttk.Scrollbar(frame,orient="vertical",command=self.table.yview); x=ttk.Scrollbar(frame,orient="horizontal",command=self.table.xview)
        self.table.configure(yscrollcommand=y.set,xscrollcommand=x.set)
        self.table.pack(side="top",fill="both",expand=True,padx=(8,0),pady=(8,0)); y.pack(side="right",fill="y",padx=(0,8),pady=(8,0)); x.pack(side="bottom",fill="x",padx=8,pady=(0,8))
        self.refresh_rows()

    def refresh_rows(self):
        try:
            with get_connection() as connection:
                rooms = connection.execute(
                    """SELECT DISTINCT r.room_number
                       FROM room_allocations a
                       JOIN accommodation_rooms r ON r.id=a.room_id
                       WHERE a.participant_college_id=? AND r.is_active=1
                       ORDER BY r.room_number""",
                    (self.college_id,),
                ).fetchall()
                room_text = ", ".join(str(row["room_number"]) for row in rooms) or "Not allocated"

                students = connection.execute(
                    """SELECT pin_number AS person_code, participant_name AS full_name,
                              gender, date_of_birth, year_or_branch AS branch, mobile,
                              id, 'STUDENT' AS kind
                       FROM students
                       WHERE college_id=? AND is_active=1""",
                    (self.college_id,),
                ).fetchall()
                staff = connection.execute(
                    """SELECT COALESCE(staff_code,'') AS person_code, full_name,
                              gender, date_of_birth, '' AS branch, mobile,
                              id, 'STAFF' AS kind
                       FROM staff_members
                       WHERE college_id=? AND is_active=1
                         AND staff_category='PARTICIPATING_FACULTY'""",
                    (self.college_id,),
                ).fetchall()

                # Load the official fee rates and payment markers once. Staff are
                # charged only when they have at least one event assignment at
                # the corresponding competition level.
                fee_rows = connection.execute(
                    """SELECT charge_code, amount_paise
                       FROM fee_rules
                       WHERE charge_code IN ('STUDENT_REGIONAL','STUDENT_STATE','FACULTY_EVENT')"""
                ).fetchall()
                fee_rates = {row["charge_code"]: int(row["amount_paise"]) for row in fee_rows}
                paid_rows = connection.execute(
                    """SELECT notes, level_code, COALESCE(SUM(amount_paise),0) AS paid_paise
                       FROM payment_records
                       WHERE college_id=? AND notes LIKE 'PERSON_PAYMENT|%'
                       GROUP BY notes, level_code""",
                    (self.college_id,),
                ).fetchall()
                paid_by_marker = {
                    (row["notes"], row["level_code"]): int(row["paid_paise"])
                    for row in paid_rows
                }
                level_ids = {
                    row["code"]: int(row["id"])
                    for row in connection.execute(
                        "SELECT id, code FROM competition_levels WHERE code IN ('REGIONAL','STATE')"
                    ).fetchall()
                }
                staff_event_counts = {}
                if level_ids:
                    staff_event_rows = connection.execute(
                        """SELECT a.staff_id, cl.code AS level_code, COUNT(*) AS event_count
                           FROM staff_event_assignments a
                           JOIN competition_levels cl ON cl.id=a.competition_level_id
                           JOIN staff_members sm ON sm.id=a.staff_id
                           WHERE sm.college_id=? AND sm.is_active=1
                             AND sm.staff_category='PARTICIPATING_FACULTY'
                             AND cl.code IN ('REGIONAL','STATE')
                           GROUP BY a.staff_id, cl.code""",
                        (self.college_id,),
                    ).fetchall()
                    staff_event_counts = {
                        (int(row["staff_id"]), row["level_code"]): int(row["event_count"])
                        for row in staff_event_rows
                    }

                data = []
                for person in list(students) + list(staff):
                    status = {}
                    for level in ("REGIONAL", "STATE"):
                        if person["kind"] == "STUDENT":
                            charge = f"STUDENT_{level}"
                            marker = f"PERSON_PAYMENT|STUDENT|{int(person['id'])}|{level}"
                            fee = fee_rates.get(charge, 0)
                            paid = paid_by_marker.get((marker, level), 0)
                            status[level] = (
                                "Paid" if fee > 0 and paid >= fee else "Unpaid"
                            )
                        else:
                            marker = f"PERSON_PAYMENT|STAFF|{int(person['id'])}|{level}"
                            event_count = staff_event_counts.get((int(person["id"]), level), 0)
                            if event_count == 0:
                                status[level] = "No Event"
                            else:
                                fee = fee_rates.get("FACULTY_EVENT", 0)
                                paid = paid_by_marker.get((marker, level), 0)
                                status[level] = (
                                    "Paid" if fee > 0 and paid >= fee else "Unpaid"
                                )
                    data.append((
                        person["person_code"] or "—",
                        person["full_name"],
                        person["gender"] or "—",
                        room_text,
                        status["REGIONAL"],
                        status["STATE"],
                    ))

            query = self.search_entry.get().strip().casefold()
            self.table.delete(*self.table.get_children())
            for values in data:
                if query and query not in " ".join(str(value) for value in values).casefold():
                    continue
                self.table.insert("", "end", values=values)
            self.count_label.configure(
                text=f"{len(self.table.get_children())} shown · {len(data)} total"
            )
        except Exception as exc:
            messagebox.showerror("Participant list failed", str(exc), parent=self)

    def export_excel(self):
        path=filedialog.asksaveasfilename(parent=self,title="Export college participants",defaultextension=".xlsx",filetypes=[("Excel workbook","*.xlsx")],initialfile="college-participants.xlsx")
        if not path:return
        try:
            workbook=Workbook(); sheet=workbook.active; sheet.title="Participants"
            sheet.append([self.table.heading(c,"text") for c in self.columns])
            for item in self.table.get_children(): sheet.append(list(self.table.item(item,"values")))
            sheet.freeze_panes="A2"; sheet.auto_filter.ref=sheet.dimensions
            for col in sheet.columns:
                letter=col[0].column_letter; sheet.column_dimensions[letter].width=min(34,max(12,max(len(str(c.value or "")) for c in col)+2))
            workbook.save(path); messagebox.showinfo("Export complete",f"Exported {len(self.table.get_children())} rows.",parent=self)
        except Exception as exc: messagebox.showerror("Excel export failed",str(exc),parent=self)


class EventResultsWindow(WorkspaceWindow):
    """Enter official finishing positions for individual and team events."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Points Entry")
        fit_window(self, 1480, 980, 1180, 760, maximize=True)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {"All Colleges": None}
        self.college_options.update({
            f'{row["college_code"]} · {row["name"]}': int(row["id"])
            for row in self.colleges
        })
        with get_connection() as connection:
            self.events = EventService(connection).list_events()
            self.staff_events = StaffService(connection).list_staff_events()
        self.event_options = {
            f'{row["event_name"]} · {row["gender_category"]}':
                ("STUDENT", int(row["id"]), row["sport_type"])
            for row in self.events
        }
        self.event_options.update({
            f'STAFF · {row["event_name"]} · {row["gender_category"]}':
                ("STAFF", int(row["id"]), "games")
            for row in self.staff_events
        })
        self._build()
        self.refresh_participants()
        self.refresh_results()
        self.after(3000, self._auto_refresh_results)

    def _build(self):
        ctk.CTkLabel(self, text="Position-based Points Entry",
            font=ctk.CTkFont(size=25, weight="bold")).pack(anchor="w", padx=22, pady=(18, 4))
        selectors = ctk.CTkFrame(self)
        selectors.pack(fill="x", padx=20, pady=(0, 10))
        self.level_var = tk.StringVar(value="Regional")
        self.college_var = tk.StringVar(value=next(iter(self.college_options), ""))
        self.category_var = tk.StringVar(value="Sports")
        self.participant_type_var = tk.StringVar(value="Students")
        self.entry_mode_var = tk.StringVar(value="Individual")
        student_events = [k for k, value in self.event_options.items() if value[0] == "STUDENT" and value[2] == "athletics"]
        self.event_var = tk.StringVar(value=next(iter(student_events), ""))
        for col, label in enumerate(("Level", "Category", "College", "Participant", "Event", "Scoring mode")):
            ctk.CTkLabel(selectors, text=label).grid(row=0, column=col, padx=8, pady=(10, 2), sticky="w")
        ctk.CTkOptionMenu(selectors, values=["Regional", "State"], variable=self.level_var,
            command=lambda _v: (self.refresh_participants(), self.refresh_results())).grid(row=1, column=0, padx=8, pady=(0, 10), sticky="w")
        self.category_menu = ctk.CTkOptionMenu(
            selectors, values=["Sports", "Games"], variable=self.category_var,
            command=self.on_category_changed, width=120,
        )
        self.category_menu.grid(row=1, column=1, padx=8, pady=(0, 10), sticky="w")
        ctk.CTkOptionMenu(selectors, values=list(self.college_options),
            variable=self.college_var,
            command=lambda _v: (self.refresh_participants(), self.refresh_results()),
            width=260).grid(row=1, column=2, padx=8, pady=(0, 10), sticky="w")
        self.participant_menu = ctk.CTkOptionMenu(
            selectors, values=["Students", "Staff"], variable=self.participant_type_var,
            command=self.on_participant_type_changed, width=110,
            state="disabled",
        )
        self.participant_menu.grid(row=1, column=3, padx=8, pady=(0, 10), sticky="w")
        self.event_menu = ctk.CTkOptionMenu(selectors, values=student_events or ["No events"],
            variable=self.event_var,
            command=self.on_event_changed, width=270)
        self.event_menu.grid(row=1, column=4, padx=8, pady=(0, 10), sticky="w")
        self.entry_mode_menu = ctk.CTkOptionMenu(
            selectors, values=["Individual", "Team"], variable=self.entry_mode_var,
            command=lambda _v: (self.refresh_participants(), self.refresh_results()), width=120,
        )
        self.entry_mode_menu.grid(row=1, column=5, padx=8, pady=(0, 10), sticky="w")

        entry = ctk.CTkFrame(self, fg_color="transparent")
        entry.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        ctk.CTkLabel(entry,
            text="Select one participant for an individual event, or select all team members for a team event.",
            font=ctk.CTkFont(size=15, weight="bold"), wraplength=1100
        ).pack(anchor="w", padx=12, pady=(8, 6))
        self.participant_count_label = ctk.CTkLabel(
            entry, text="Loading participants…", text_color=("gray35", "gray70")
        )
        self.participant_count_label.pack(anchor="w", padx=12, pady=(0, 4))
        participant_table_frame = ctk.CTkFrame(entry, fg_color="transparent")
        participant_table_frame.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.participant_table = ttk.Treeview(
            participant_table_frame, columns=("pin", "name", "college", "position", "points"),
            show="headings", selectmode="extended", height=7)
        participant_vertical = ttk.Scrollbar(
            participant_table_frame, orient="vertical", command=self.participant_table.yview
        )
        self.participant_table.configure(yscrollcommand=participant_vertical.set)
        self._participant_column_specs = {
            "chest": ("Chest No.", 110), "pin": ("PIN / CFMS ID", 150),
            "name": ("Participant Name", 260), "college": ("College", 250),
            "position": ("Position", 110), "points": ("Points", 80),
        }
        for key in ("pin", "name", "college", "position", "points"):
            label, width = self._participant_column_specs[key]
            self.participant_table.heading(key, text=label)
            self.participant_table.column(key, width=width, minwidth=70)
        self.participant_table.pack(side="left", fill="both", expand=True)
        participant_vertical.pack(side="right", fill="y")
        _add_horizontal_scrollbar(self.participant_table, participant_table_frame)

        controls = ctk.CTkFrame(entry, fg_color="transparent")
        controls.pack(fill="x", padx=12, pady=(0, 12))
        self.position_var = tk.StringVar(value="1st")
        ctk.CTkLabel(controls, text="Finishing position").pack(side="left", padx=(0, 6))
        ctk.CTkOptionMenu(controls, values=["1st", "2nd", "3rd", "Tie"],
            variable=self.position_var, width=120).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(controls,
            text="Sports: 5 / 3 / 2; tie = 1 point. Games: 10 / 5 / 3; tie = 0 points.",
            text_color=("gray35", "gray70")).pack(side="left", padx=8)
        ctk.CTkButton(controls, text="Save Position & Points",
            command=self.save_positions, width=190).pack(side="right", padx=(8, 0))
        ctk.CTkButton(controls, text="View Team Members",
            command=self.view_selected_team_members, width=165).pack(side="right", padx=(8, 0))
        ctk.CTkButton(controls, text="Winnings & Export",
            command=self.open_winnings, width=170).pack(side="right")

        results_frame = ctk.CTkFrame(self)
        results_frame.pack(fill="both", expand=True, padx=20, pady=(0, 14))
        ctk.CTkLabel(results_frame, text="Recorded winners",
            font=ctk.CTkFont(size=16, weight="bold")).pack(anchor="w", padx=12, pady=(8, 4))
        self.results_count_label = ctk.CTkLabel(
            results_frame, text="0 recorded results", text_color=("gray35", "gray70")
        )
        self.results_count_label.pack(anchor="w", padx=12, pady=(0, 4))
        results_table_frame = ctk.CTkFrame(results_frame, fg_color="transparent")
        results_table_frame.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self.results_table = ttk.Treeview(results_table_frame,
            columns=("position", "participant", "college", "event", "points"),
            show="headings", height=4)
        results_vertical = ttk.Scrollbar(
            results_table_frame, orient="vertical", command=self.results_table.yview
        )
        self.results_table.configure(yscrollcommand=results_vertical.set)
        for key, label, width in (
            ("position", "Position", 100), ("participant", "Participant / Team Member", 260),
            ("college", "College", 300), ("event", "Event", 300), ("points", "Points", 90)):
            self.results_table.heading(key, text=label)
            self.results_table.column(key, width=width, minwidth=70)
        self.results_table.pack(side="left", fill="both", expand=True)
        results_vertical.pack(side="right", fill="y")
        _add_horizontal_scrollbar(self.results_table, results_table_frame)

    def open_winnings(self):
        EventWinningsWindow(self)

    def _filtered_event_options(self):
        if self.participant_type_var.get() == "Staff":
            return [key for key, value in self.event_options.items() if value[0] == "STAFF"]
        wanted = "athletics" if self.category_var.get() == "Sports" else "games"
        return [
            key for key, value in self.event_options.items()
            if value[0] == "STUDENT" and str(value[2]).casefold() == wanted
        ]

    def on_category_changed(self, _value=None):
        if self.category_var.get() == "Sports":
            self.participant_type_var.set("Students")
            self.participant_menu.configure(values=["Students"], state="disabled")
            self.entry_mode_var.set("Individual")
            self.entry_mode_menu.configure(state="disabled")
        else:
            self.participant_type_var.set("Students")
            self.participant_menu.configure(values=["Students", "Staff"], state="normal")
            self.entry_mode_menu.configure(state="normal")
        self.on_participant_type_changed()

    def on_participant_type_changed(self, _value=None):
        options = self._filtered_event_options()
        self.event_var.set(options[0] if options else "")
        self.event_menu.configure(values=options or ["No events"], state="normal" if options else "disabled")
        self.on_event_changed()

    def _staff_event_is_team(self, event_id):
        with get_connection() as connection:
            row = connection.execute(
                "SELECT event_format FROM staff_event_participation_limits WHERE staff_event_id=?",
                (int(event_id),),
            ).fetchone()
        return bool(row and str(row["event_format"]).upper() == "TEAM")

    def on_event_changed(self, _value=None):
        option = self.event_options.get(self.event_var.get())
        if self.participant_type_var.get() == "Staff":
            is_team_event = bool(option and option[0] == "STAFF" and self._staff_event_is_team(option[1]))
            if not is_team_event:
                self.entry_mode_var.set("Individual")
            self.entry_mode_menu.configure(state="normal" if is_team_event else "disabled")
        elif self.category_var.get() == "Games":
            self.entry_mode_menu.configure(state="normal")
        self.refresh_participants()
        self.refresh_results()

    def _position_label(self, row):
        if row.get("tied"):
            return "4th (Tie)" if row.get("place") == 4 else "Tie"
        return {1: "1st", 2: "2nd", 3: "3rd", 4: "4th"}.get(row.get("place"), "—")

    def refresh_participants(self):
        option = self.event_options.get(self.event_var.get())
        college_id = self.college_options.get(self.college_var.get())
        if option is None:
            self.participant_table.delete(*self.participant_table.get_children())
            if hasattr(self, "participant_count_label"):
                self.participant_count_label.configure(text="No event selected.")
            return
        kind, event_id, sport_type = option
        show_chest = kind == "STUDENT"
        team_mode = (
            self.entry_mode_var.get() == "Team"
            and (
                (kind == "STUDENT" and str(sport_type).casefold() == "games")
                or (kind == "STAFF" and self._staff_event_is_team(event_id))
            )
        )
        visible_columns = (("chest",) if show_chest else ()) + ("pin", "name", "college", "position", "points")
        self.participant_table.configure(columns=visible_columns)
        for key in visible_columns:
            label, width = self._participant_column_specs[key]
            self.participant_table.heading(key, text=label)
            self.participant_table.column(key, width=width, minwidth=70)
        try:
            with get_connection() as connection:
                synced_assignments = EventPointsService(connection).sync_approved_event_preferences(
                    competition_level=self.level_var.get()
                )
                level_id = connection.execute(
                    "SELECT id FROM competition_levels WHERE code=?",
                    (self.level_var.get().upper(),)).fetchone()["id"]
                if kind == "STAFF":
                    rows = connection.execute(
                        """SELECT a.id, s.college_id, s.staff_code AS pin_number,
                                  s.full_name AS participant_name, c.college_code,
                                  c.name AS college_name, rr.points, rr.place, rr.tied
                           FROM staff_event_assignments a
                           JOIN staff_members s ON s.id=a.staff_id
                           JOIN colleges c ON c.id=s.college_id
                           LEFT JOIN staff_event_result_entries rr ON rr.assignment_id=a.id
                           WHERE a.staff_event_id=? AND a.competition_level_id=?
                             AND (? IS NULL OR s.college_id=?) AND s.is_active=1
                           ORDER BY c.college_code, s.full_name COLLATE NOCASE""",
                        (event_id, level_id, college_id, college_id)).fetchall()
                else:
                    rows = connection.execute(
                        """SELECT a.id, COALESCE(s.chest_number, cn.chest_number, a.chest_number) AS chest_number,
                                  s.pin_number, s.participant_name, c.id AS college_id,
                                  c.college_code, c.name AS college_name, rr.points, rr.place, rr.tied
                           FROM event_assignments a
                           JOIN students s ON s.id=a.student_id
                           JOIN colleges c ON c.id=s.college_id
                           LEFT JOIN event_chest_numbers cn ON cn.assignment_id=a.id
                           LEFT JOIN event_result_entries rr ON rr.assignment_id=a.id
                           WHERE a.event_id=? AND a.competition_level_id=?
                             AND (? IS NULL OR s.college_id=?) AND a.is_active=1 AND s.is_active=1
                           ORDER BY c.college_code, s.participant_name COLLATE NOCASE""",
                        (event_id, level_id, college_id, college_id)).fetchall()
            self.participant_table.delete(*self.participant_table.get_children())
            self.team_assignment_map = {}
            self.participant_team_members_map = {}
            if team_mode:
                grouped = {}
                for row in rows:
                    grouped.setdefault(int(row["college_id"]), []).append(dict(row))
                for college_id_value, members in grouped.items():
                    first = members[0]
                    places = {self._position_label(member) for member in members}
                    point_values = {member["points"] for member in members}
                    position = next(iter(places)) if len(places) == 1 else ("Mixed" if places else "—")
                    points = next(iter(point_values)) if len(point_values) == 1 else (max((p for p in point_values if p is not None), default=None))
                    iid = f"TEAM_{college_id_value}"
                    self.team_assignment_map[iid] = [int(member["id"]) for member in members]
                    self.participant_team_members_map[iid] = members
                    self.participant_table.insert("", "end", iid=iid, values=(
                        "—", f"TEAM · {len(members)} players", 
                        f'{first["college_code"]} · {first["college_name"]}',
                        position, points if points is not None else "—",
                    ))
            else:
                for row in rows:
                    position = self._position_label(dict(row))
                    values = (
                        row["chest_number"] or "—", row["pin_number"] or "—", row["participant_name"],
                        f'{row["college_code"]} · {row["college_name"]}', position,
                        row["points"] if row["points"] is not None else "—") if show_chest else (
                        row["pin_number"] or "—", row["participant_name"],
                        f'{row["college_code"]} · {row["college_name"]}', position,
                        row["points"] if row["points"] is not None else "—")
                    self.participant_table.insert("", "end", iid=str(row["id"]), values=values)
            display_count = len(grouped) if team_mode else len(rows)
            if display_count == 0:
                with get_connection() as pending_connection:
                    pending = pending_connection.execute(
                        """SELECT COUNT(DISTINCT s.id)
                           FROM participant_event_preferences p
                           JOIN students s ON s.id=p.student_id
                           WHERE p.match_status IN ('MATCHED', 'ASSIGNED')
                             AND p.event_id=? AND s.is_active=1
                             AND s.approval_status<>'APPROVED'
                             AND (? IS NULL OR s.college_id=?)""",
                        (event_id, college_id, college_id),
                    ).fetchone()[0]
                detail = (
                    f" · {pending} student(s) have this event selected but are not approved yet."
                    if pending else " · No approved event assignments found for this event and level."
                )
            else:
                detail = " · Select one college team to award its result to all assigned players." if team_mode else ""
            self.participant_count_label.configure(
                text=f"{display_count} {'college team(s)' if team_mode else 'participant(s)'} loaded · {self.level_var.get()} · {self.category_var.get()}"
                + detail
            )
        except Exception as exc:
            if hasattr(self, "participant_count_label"):
                self.participant_count_label.configure(text="Could not load participants; see error details.")
            messagebox.showerror("Participant list failed", str(exc), parent=self)

    def save_positions(self):
        selected = self.participant_table.selection()
        if not selected:
            messagebox.showwarning("Select participants",
                "Select one person for an individual event, or all members of the winning team.", parent=self)
            return
        option = self.event_options.get(self.event_var.get())
        if option is None:
            return
        kind, _event_id, sport_type = option
        selected_ids = []
        for value in selected:
            if value in getattr(self, "team_assignment_map", {}):
                selected_ids.extend(self.team_assignment_map[value])
            else:
                selected_ids.append(int(value))
        choice = self.position_var.get()
        tied = choice == "Tie"
        place = 1 if tied and sport_type == "games" else 4 if tied else {"1st": 1, "2nd": 2, "3rd": 3}[choice]
        try:
            with get_connection() as connection:
                service = EventPointsService(connection)
                ids = selected_ids
                if kind == "STAFF":
                    service.record_staff_placement(
                        assignment_ids=ids, place=min(place, 3), tied=tied)
                else:
                    service.record_placements(
                        assignment_ids=ids, place=place, tied=tied)
            messagebox.showinfo("Results saved",
                f"Saved {choice} position for {len(selected)} participant(s). Points were calculated automatically.",
                parent=self)
            self.refresh_participants()
            self.refresh_results()
        except Exception as exc:
            messagebox.showerror("Position not saved", str(exc), parent=self)

    def view_selected_team_members(self):
        """Show the player names behind a selected team row."""
        members = None
        participant_selection = self.participant_table.selection()
        if participant_selection:
            members = getattr(self, "participant_team_members_map", {}).get(participant_selection[0])
        if members is None:
            result_selection = self.results_table.selection()
            if result_selection:
                members = getattr(self, "result_team_members_map", {}).get(result_selection[0])
        if not members:
            messagebox.showinfo(
                "Select a team",
                "Select a TEAM row in the participant list or recorded winners first.",
                parent=self,
            )
            return
        dialog = ctk.CTkToplevel(self)
        dialog.title("Team Members")
        fit_window(dialog, 720, 460, 520, 340)
        dialog.transient(self)
        dialog.grab_set()
        first = members[0]
        ctk.CTkLabel(
            dialog,
            text=f'{first["college_code"]} · {first["college_name"]}',
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(14, 8))
        table = ttk.Treeview(dialog, columns=("pin", "name", "chest"), show="headings")
        for key, label, width in (
            ("pin", "PIN", 180), ("name", "Player name", 300), ("chest", "Chest No.", 110),
        ):
            table.heading(key, text=label)
            table.column(key, width=width, minwidth=80)
        for member in members:
            table.insert("", "end", values=(
                member.get("pin_number") or "—",
                member.get("participant_name") or "—",
                member.get("chest_number") or "—",
            ))
        table.pack(fill="both", expand=True, padx=16, pady=(0, 16))

    def _auto_refresh_results(self):
        if not self.winfo_exists():
            return
        self.refresh_results(silent=True)
        self.after(3000, self._auto_refresh_results)

    def refresh_results(self, silent=False):
        if not hasattr(self, "results_table"):
            return
        option = self.event_options.get(self.event_var.get())
        college_id = self.college_options.get(self.college_var.get())
        if option is None:
            self.results_table.delete(*self.results_table.get_children())
            return
        kind, event_id, _sport_type = option
        try:
            with get_connection() as connection:
                service = EventPointsService(connection)
                rows = (service.list_staff_event_results(
                    competition_level=self.level_var.get(), event_id=event_id, college_id=college_id)
                    if kind == "STAFF" else service.list_event_results(
                    competition_level=self.level_var.get(), event_id=event_id, college_id=college_id))
            self.results_table.delete(*self.results_table.get_children())
            self.result_team_members_map = {}
            team_view = (
                self.entry_mode_var.get() == "Team"
                and (
                    (kind == "STUDENT" and str(_sport_type).casefold() == "games")
                    or (kind == "STAFF" and self._staff_event_is_team(event_id))
                )
            )
            if team_view:
                grouped = {}
                for row in rows:
                    key = (int(row["college_id"]), row.get("place"), row.get("tied"),
                           row["event_id"], row["points"])
                    grouped.setdefault(key, []).append(row)
                display_rows = []
                for index, members in enumerate(grouped.values()):
                    first = dict(members[0])
                    first["participant_name"] = f"TEAM · {len(members)} players"
                    first["points"] = max(int(member["points"] or 0) for member in members)
                    display_id = f"RESULT_TEAM_{index}_{first['college_id']}"
                    self.result_team_members_map[display_id] = members
                    display_rows.append((display_id, first))
            else:
                display_rows = [(str(row["id"]), row) for row in rows]
            if not display_rows:
                self.results_table.insert(
                    "", "end", values=("—", "No results recorded yet", "—", "—", "—")
                )
            for display_id, row in display_rows:
                self.results_table.insert("", "end", iid=display_id, values=(
                    self._position_label(row), row["participant_name"],
                    f'{row["college_code"]} · {row["college_name"]}',
                    row["event_name"], row["points"]))
            self.results_count_label.configure(
                text=f"{len(display_rows)} {'team result(s)' if team_view else 'recorded result(s)'}"
            )
        except Exception as exc:
            if hasattr(self, "results_count_label"):
                self.results_count_label.configure(text="Could not load results; see error details.")
            if not silent:
                messagebox.showerror("Results refresh failed", str(exc), parent=self)


class EventPreferenceReviewWindow(WorkspaceWindow):
    """Reviews event choices extracted from college workbooks."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Imported Event Choices")
        fit_window(self, 1160, 650, 760, 500, maximize=True)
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
        self.table.configure(yscrollcommand=lambda first, last: (
            scroll.set(first, last), self.after_idle(self._render_approval_cells)
        ))
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        _add_horizontal_scrollbar(self.table, frame)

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


class ChestNumberAllocatorWindow(WorkspaceWindow):
    """Allocate one competition-wide random chest number per athletics student."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Chest Number Allocator")
        fit_window(self, 1180, 760, 780, 520, maximize=True)
        self._build()
        self.refresh_candidates()

    def _build(self):
        ctk.CTkLabel(self, text="Chest Number Allocator",
            font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w", padx=20, pady=(18, 3))
        ctk.CTkLabel(self, text="Each athletics student receives one random number for the whole IPSGM competition. The same number is used in every sport.",
            text_color=("gray40", "gray70"), wraplength=1080, justify="left").pack(anchor="w", padx=20, pady=(0, 12))
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=20, pady=(0, 10))
        self.colleges = CollegeService().list_colleges()
        self.college_options = {f'{r["college_code"]} · {r["name"]}': int(r["id"]) for r in self.colleges}
        self.college_filter_var = tk.StringVar(value="All Colleges")
        self.search_entry = ctk.CTkEntry(toolbar, placeholder_text="Search PIN, name, college or sport", width=280)
        self.search_entry.pack(side="left", padx=6)
        self.search_entry.bind("<KeyRelease>", lambda _event: self.refresh_candidates())
        ctk.CTkOptionMenu(toolbar, values=["All Colleges", *self.college_options], variable=self.college_filter_var,
            width=270, command=lambda _v: self.refresh_candidates()).pack(side="left", padx=6)
        ctk.CTkButton(toolbar, text="Select All Ready", command=self.select_all_eligible, width=140).pack(side="left", padx=4)
        ctk.CTkButton(toolbar, text="Allocate Selected", command=self.allocate_selected, width=155).pack(side="left", padx=4)
        ctk.CTkButton(toolbar, text="Export Excel", command=self.export_allocations, width=120).pack(side="left", padx=4)
        self.status = ctk.CTkLabel(self, text="0 participating students")
        self.status.pack(anchor="w", padx=22, pady=(0, 6))
        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        columns = ("pin", "name", "college", "sports", "chest", "status")
        self.table = ttk.Treeview(frame, columns=columns, show="headings", selectmode="extended")
        for key, label, width in (
            ("pin", "Student PIN", 145), ("name", "Student", 210), ("college", "College", 260),
            ("sports", "Sports / Events", 340), ("chest", "Chest Number", 125), ("status", "Allocation Status", 160)):
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=75)
        vertical = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.table.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        vertical.pack(side="right", fill="y", padx=(0, 8), pady=(8, 0))
        horizontal.pack(side="bottom", fill="x", padx=8, pady=(0, 8))

    def refresh_candidates(self):
        if not hasattr(self, "table"):
            return
        self.table.delete(*self.table.get_children())
        self.row_students = {}
        try:
            college_id = self.college_options.get(self.college_filter_var.get())
            clauses = ["s.is_active=1", "(assigned_event.id IS NOT NULL OR preferred_event.id IS NOT NULL)"]
            params = []
            if college_id is not None:
                clauses.append("s.college_id=?")
                params.append(college_id)
            search = self.search_entry.get().strip() if hasattr(self, "search_entry") else ""
            if search:
                clauses.append("(s.pin_number LIKE ? OR s.participant_name LIKE ? OR c.college_code LIKE ? OR c.name LIKE ? OR assigned_event.event_name LIKE ? OR preferred_event.event_name LIKE ?)")
                params.extend([f"%{search}%"] * 6)
            with get_connection() as connection:
                rows = connection.execute(
                    """WITH athletics_entries AS (
                           SELECT a.student_id, e.event_name
                           FROM event_assignments a
                           JOIN events e ON e.id=a.event_id
                           WHERE a.is_active=1 AND e.is_active=1
                             AND lower(trim(e.sport_type)) IN ('athletics', 'athletic', 'sports')
                           UNION
                           SELECT p.student_id, e.event_name
                           FROM participant_event_preferences p
                           JOIN events e ON e.id=p.event_id
                           WHERE p.match_status IN ('MATCHED', 'ASSIGNED')
                             AND e.is_active=1
                             AND lower(trim(e.sport_type)) IN ('athletics', 'athletic', 'sports')
                       )
                       SELECT s.id AS student_id, s.pin_number, s.participant_name,
                              s.approval_status, s.chest_number, s.college_id,
                              c.college_code, c.name AS college_name,
                              GROUP_CONCAT(DISTINCT ae.event_name) AS sports
                       FROM students s
                       JOIN colleges c ON c.id=s.college_id
                       JOIN athletics_entries ae ON ae.student_id=s.id
                       WHERE s.is_active=1
                       """ + (" AND s.college_id=?" if college_id is not None else "") + """
                       """ + (" AND (s.pin_number LIKE ? OR s.participant_name LIKE ? OR c.college_code LIKE ? OR c.name LIKE ? OR EXISTS (SELECT 1 FROM athletics_entries ax WHERE ax.student_id=s.id AND ax.event_name LIKE ?))" if search else "") + """
                       GROUP BY s.id
                       ORDER BY c.college_code, s.participant_name COLLATE NOCASE""",
                    (([college_id] if college_id is not None else []) +
                     ([f"%{search}%"] * 5 if search else [])),
                ).fetchall()
                fees = {r["charge_code"]: int(r["amount_paise"]) for r in connection.execute(
                    "SELECT charge_code, amount_paise FROM fee_rules WHERE charge_code IN ('STUDENT_REGIONAL','STUDENT_STATE')"
                ).fetchall()}
                for row in rows:
                    sid = int(row["student_id"])
                    paid_any = False
                    for level in ("REGIONAL", "STATE"):
                        required = fees.get(f"STUDENT_{level}")
                        if required is None:
                            continue
                        marker = f"PERSON_PAYMENT|STUDENT|{sid}|{level}"
                        paid = connection.execute(
                            """SELECT COALESCE(SUM(amount_paise),0) AS total FROM payment_records
                               WHERE college_id=? AND charge_code=? AND level_code=? AND notes=?""",
                            (int(row["college_id"]), f"STUDENT_{level}", level, marker)).fetchone()
                        if int(paid["total"]) >= required:
                            paid_any = True
                            break
                    # The allocator must list only approved students whose
                    # full participation fee has been paid for at least one level.
                    # Keep unpaid and unapproved participants out of this window.
                    if row["approval_status"] != "APPROVED" or not paid_any:
                        continue
                    if row["chest_number"] is not None:
                        status = "Allocated"
                    else:
                        status = "Ready to allocate"
                    iid = str(sid)
                    self.table.insert("", "end", iid=iid, values=(
                        row["pin_number"], row["participant_name"], f'{row["college_code"]} · {row["college_name"]}',
                        row["sports"] or "", str(row["chest_number"]) if row["chest_number"] is not None else "", status))
                    self.row_students[iid] = sid
            allocated = sum(self.table.set(i, "status") == "Allocated" for i in self.table.get_children())
            ready = sum(self.table.set(i, "status") == "Ready to allocate" for i in self.table.get_children())
            self.status.configure(text=f"{len(rows)} unique participating students · {allocated} already numbered · {ready} ready")
        except Exception as exc:
            messagebox.showerror("Allocator refresh failed", str(exc), parent=self)

    def select_all_eligible(self):
        self.table.selection_set([i for i in self.table.get_children() if self.table.set(i, "status") == "Ready to allocate"])

    def allocate_selected(self):
        selected = [i for i in self.table.selection() if self.table.set(i, "status") == "Ready to allocate"]
        if not selected:
            messagebox.showwarning("Select participants", "Select approved, paid students who are ready for allocation.", parent=self)
            return
        if not messagebox.askyesno("Confirm chest-number allocation",
            f"Allocate one unique random whole number to {len(selected)} selected student(s)? Existing numbers will not change.", parent=self):
            return
        try:
            with get_connection() as connection:
                outcomes = ParticipantAssignmentService(connection).allocate_chest_numbers([self.row_students[i] for i in selected])
            self.refresh_candidates()
            messagebox.showinfo(
                "Allocation complete",
                f"Chest numbers allocated to {len(outcomes)} student(s).\n"
                "The numbers are now visible in the allocation table.",
                parent=self,
            )
        except Exception as exc:
            messagebox.showerror("Allocation failed", str(exc), parent=self)

    def export_allocations(self):
        destination = filedialog.asksaveasfilename(
            parent=self, title="Export chest-number allocation list",
            defaultextension=".xlsx", filetypes=[("Excel workbook", "*.xlsx")],
            initialfile="IPSGM_Chest_Number_Allocations.xlsx")
        if not destination:
            return
        try:
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Chest Numbers"
            sheet.append(["Student PIN", "Student", "College", "Sports / Events", "Chest Number", "Status"])
            for item in self.table.get_children():
                sheet.append(list(self.table.item(item, "values")))
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for column in sheet.columns:
                letter = column[0].column_letter
                sheet.column_dimensions[letter].width = min(
                    42, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
            workbook.save(destination)
            messagebox.showinfo(
                "Export complete",
                f"Exported {len(self.table.get_children())} unique student rows to Excel.",
                parent=self)
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)


class EventWinningsWindow(WorkspaceWindow):
    """Live position and winnings report with Excel export."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Winnings · Live Results")
        fit_window(self, 1500, 900, 1100, 650, maximize=True)
        self.colleges = CollegeService().list_colleges()
        self.college_options = {"All Colleges": None}
        self.college_options.update({
            f'{row["college_code"]} · {row["name"]}': int(row["id"])
            for row in self.colleges
        })
        with get_connection() as connection:
            self.events = EventService(connection).list_events()
            self.staff_events = StaffService(connection).list_staff_events()
        self.event_options = {"All Events": ("ALL", None)}
        self.event_options.update({
            f'{row["event_name"]} · {row["gender_category"]}': ("STUDENT", int(row["id"]))
            for row in self.events
        })
        self.event_options.update({
            f'STAFF · {row["event_name"]} · {row["gender_category"]}': ("STAFF", int(row["id"]))
            for row in self.staff_events
        })
        self._build()
        self.refresh_results()
        self.after(3000, self._auto_refresh_results)

    def _build(self):
        ctk.CTkLabel(self, text="Winnings · Live Results",
            font=ctk.CTkFont(size=26, weight="bold")).pack(anchor="w", padx=22, pady=(18, 5))
        filters = ctk.CTkFrame(self)
        filters.pack(fill="x", padx=20, pady=(0, 12))
        self.level_var = tk.StringVar(value="Regional")
        self.college_var = tk.StringVar(value="All Colleges")
        self.event_var = tk.StringVar(value=next(iter(self.event_options), ""))
        for col, label in enumerate(("Competition level", "College", "Event")):
            ctk.CTkLabel(filters, text=label).grid(row=0, column=col, padx=10, pady=(10, 2), sticky="w")
        ctk.CTkOptionMenu(filters, values=["Regional", "State"], variable=self.level_var,
            command=lambda _v: self.refresh_results()).grid(row=1, column=0, padx=10, pady=(0, 10), sticky="w")
        ctk.CTkOptionMenu(filters, values=list(self.college_options), variable=self.college_var,
            command=lambda _v: self.refresh_results(), width=320).grid(row=1, column=1, padx=10, pady=(0, 10), sticky="w")
        self.event_menu = ctk.CTkOptionMenu(filters, values=list(self.event_options) or ["No events"],
            variable=self.event_var, command=lambda _v: self.refresh_results(), width=380)
        self.event_menu.grid(row=1, column=2, padx=10, pady=(0, 10), sticky="w")
        ctk.CTkButton(filters, text="Export Winnings to Excel",
            command=self.export_winnings, width=190).grid(row=1, column=3, padx=10, pady=(0, 10))
        table_frame = ctk.CTkFrame(self, fg_color="transparent")
        table_frame.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        self.results_table = ttk.Treeview(table_frame,
            columns=("position", "participant", "college", "event", "points"),
            show="headings", height=25)
        for key, label, width in (
            ("position", "Position", 110), ("participant", "Participant / Team Member", 300),
            ("college", "College", 390), ("event", "Event", 320), ("points", "Points", 100)):
            self.results_table.heading(key, text=label)
            self.results_table.column(key, width=width, minwidth=80, anchor="w")
        self.results_table.pack(fill="both", expand=True)
        _add_horizontal_scrollbar(self.results_table, table_frame)

    def _auto_refresh_results(self):
        if not self.winfo_exists():
            return
        self.refresh_results(silent=True)
        self.after(3000, self._auto_refresh_results)

    def _load_rows(self):
        option = self.event_options.get(self.event_var.get())
        college_id = self.college_options.get(self.college_var.get())
        if option is None:
            return []
        kind, event_id = option
        with get_connection() as connection:
            service = EventPointsService(connection)
            if kind == "ALL":
                student_rows = service.list_event_results(
                    competition_level=self.level_var.get(), college_id=college_id)
                staff_rows = service.list_staff_event_results(
                    competition_level=self.level_var.get(), college_id=college_id)
                student_limits = {
                    int(row["id"]): row["max_on_field"]
                    for row in connection.execute(
                        "SELECT event_id AS id, max_on_field FROM event_participation_limits"
                    ).fetchall()
                }
                staff_limits = {
                    int(row["id"]): dict(row)
                    for row in connection.execute(
                        "SELECT staff_event_id AS id, max_on_field, event_format FROM staff_event_participation_limits"
                    ).fetchall()
                }
                combined = (
                    [("STUDENT", row) for row in student_rows]
                    + [("STAFF", row) for row in staff_rows]
                )
                grouped_teams = {}
                display_rows = []
                for participant_kind, row in combined:
                    limits = student_limits if participant_kind == "STUDENT" else staff_limits
                    event_limit = limits.get(int(row["event_id"]))
                    if participant_kind == "STAFF":
                        is_team_event = bool(
                            event_limit and str(event_limit.get("event_format") or "").upper() == "TEAM"
                        )
                    else:
                        max_on_field = event_limit
                        event_name = str(row.get("event_name") or "").casefold()
                        is_team_event = (
                            (max_on_field is not None and int(max_on_field) > 2)
                            or "doubles" in event_name
                            or "relay" in event_name
                        )
                    if is_team_event:
                        key = (
                            participant_kind, int(row["college_id"]), row["event_id"],
                            row.get("place"), row.get("tied"), row["points"],
                        )
                        grouped_teams.setdefault(key, []).append(row)
                    else:
                        display_rows.append((f"{participant_kind}:{row['id']}", row))
                for index, ((participant_kind, _college_id, _event_id, _place, _tied, _points), members) in enumerate(grouped_teams.items()):
                    team_row = dict(members[0])
                    team_row["participant_name"] = f"TEAM · {len(members)} players"
                    team_row["pin_number"] = ""
                    display_rows.append((f"TEAM:{participant_kind}:{index}", team_row))
                display_rows.sort(key=lambda item: (
                    str(item[1].get("event_name") or "").casefold(),
                    -(int(item[1].get("points") or 0)),
                    str(item[1].get("college_code") or ""),
                    str(item[1].get("participant_name") or "").casefold(),
                ))
                return display_rows
            if kind == "STAFF":
                rows = service.list_staff_event_results(
                    competition_level=self.level_var.get(), event_id=event_id, college_id=college_id)
                limit = connection.execute(
                    "SELECT max_on_field, event_format FROM staff_event_participation_limits WHERE staff_event_id=?",
                    (event_id,),
                ).fetchone()
            else:
                rows = service.list_event_results(
                    competition_level=self.level_var.get(), event_id=event_id, college_id=college_id)
                limit = connection.execute(
                    "SELECT max_on_field FROM event_participation_limits WHERE event_id=?",
                    (event_id,),
                ).fetchone()
        # Team events are represented by one team row per college and event.
        # The college name identifies the team; players are not split into rows.
        event_name = str(rows[0].get("event_name") or "").casefold() if rows else ""
        if kind == "STAFF":
            is_team_event = bool(
                limit and str(limit["event_format"] or "").upper() == "TEAM"
            )
        else:
            is_team_event = bool(
                (limit is not None and int(limit["max_on_field"]) > 2)
                or "doubles" in event_name
                or "relay" in event_name
            )
        if is_team_event:
            grouped = {}
            for row in rows:
                key = (row["college_id"], row.get("place"), row.get("tied"),
                       row["event_id"], row["points"])
                grouped.setdefault(key, []).append(row)
            result = []
            for members in grouped.values():
                first = dict(members[0])
                first["participant_name"] = f"TEAM · {len(members)} players"
                first["pin_number"] = ""
                result.append(first)
            return result
        return rows

    @staticmethod
    def _position(row):
        if row.get("tied"):
            return "4th (Tie)" if row.get("place") == 4 else "Tie"
        return {1: "1st", 2: "2nd", 3: "3rd", 4: "4th"}.get(row.get("place"), "—")

    def refresh_results(self, silent=False):
        if not hasattr(self, "results_table"):
            return
        try:
            rows = self._load_rows()
            self.results_table.delete(*self.results_table.get_children())
            for item in rows:
                if isinstance(item, tuple):
                    iid, row = item
                else:
                    row = item
                    iid = f"{'STAFF' if 'staff_code' in row else 'STUDENT'}:{row['id']}"
                self.results_table.insert("", "end", iid=iid, values=(
                    self._position(row), row["participant_name"],
                    f'{row["college_code"]} · {row["college_name"]}',
                    row["event_name"], row["points"]))
        except Exception as exc:
            if not silent:
                messagebox.showerror("Results refresh failed", str(exc), parent=self)

    def export_winnings(self):
        try:
            rows = self._load_rows()
            if not rows:
                messagebox.showinfo("Nothing to export", "No recorded results for these filters.", parent=self)
                return
            path = filedialog.asksaveasfilename(
                parent=self, defaultextension=".xlsx",
                filetypes=[("Excel workbook", "*.xlsx")],
                initialfile="IPSGM_Winnings.xlsx")
            if not path:
                return
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "Winnings"
            sheet.append(["Competition Level", "Event", "Position", "Participant",
                          "PIN / CFMS ID", "College Code", "College", "Points"])
            for row in rows:
                sheet.append([self.level_var.get(), row["event_name"], self._position(row),
                    row["participant_name"], row.get("pin_number", ""),
                    row["college_code"], row["college_name"], row["points"]])
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
            for column in sheet.columns:
                letter = column[0].column_letter
                sheet.column_dimensions[letter].width = min(
                    42, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
            workbook.save(path)
            messagebox.showinfo("Export complete", f"Winnings exported to:\n{path}", parent=self)
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)

