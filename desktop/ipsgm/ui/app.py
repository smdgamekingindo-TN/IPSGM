from __future__ import annotations

import tkinter as tk
import threading
from tkinter import filedialog, messagebox, ttk

try:
    import customtkinter as ctk
except ImportError:
    ctk = None

from ipsgm.services.college_service import CollegeService
from ipsgm.ui.management_windows import FeeSummaryWindow, PaymentManagementWindow, EventPreferenceReviewWindow, RoomManagementWindow, EventResultsWindow, StaffManagementWindow, StudentManagementWindow, ChestNumberAllocatorWindow
from ipsgm.services.participant_workbook_parser import ParticipantWorkbookParser
from ipsgm.services.participant_data_validator import ParticipantDataValidator
from ipsgm.services.participant_mapping_service import ParticipantMappingService, FIELD_LABELS
from ipsgm.services.participant_import_service import ParticipantImportService
from ipsgm.database.connection import get_connection
from ipsgm.config import get_database_path
from ipsgm.services.database_backup_service import DatabaseBackupService
from ipsgm.ui.import_center import ImportCenterWindow
from ipsgm.ui.window_utils import fit_window

COLLEGE_FORM_FIELDS = (
    ("college_code", "College code"),
    ("name", "College name"),
    ("district", "District"),
    ("student_strength", "Total student strength"),
    ("contact_person", "Coordinator / contact person"),
    ("contact_phone", "Contact phone"),
)


class IPSGMApplication(ctk.CTk if ctk else tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("IPSGM Management")
        self.geometry("1180x760")
        self.minsize(760, 560)
        self.colleges = CollegeService()
        self.selected_college_id: int | None = None
        self.entries: dict[str, object] = {}

        if ctk:
            ctk.set_appearance_mode("System")
            ctk.set_default_color_theme("blue")
            self._build_ui()
            self.refresh_colleges()
        else:
            tk.Label(self, text="IPSGM MANAGEMENT", font=("Arial", 22, "bold")).pack(pady=30)
            tk.Label(self, text="Install dependencies: pip install -r requirements.txt").pack()

    def _build_ui(self):
        self.configure(fg_color=("#F4F6FA", "#111827"))
        # Start within the available display area instead of assuming a
        # particular monitor resolution.
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        initial_w = max(480, min(1280, int(screen_w * 0.92)))
        initial_h = max(380, min(860, int(screen_h * 0.90)))
        self.geometry(f"{initial_w}x{initial_h}")
        self.minsize(min(700, max(480, int(screen_w * 0.85))),
                     min(520, max(380, int(screen_h * 0.75))))

        style = ttk.Style(self)
        style.configure("Treeview", rowheight=29, font=("Arial", 10),
                        background="#FFFFFF", fieldbackground="#FFFFFF",
                        foreground="#17243A")
        style.configure("Treeview.Heading", font=("Arial", 10, "bold"),
                        background="#E9EEF5", foreground="#17243A",
                        padding=(8, 8))
        style.map("Treeview", background=[("selected", "#DCEBFF")],
                  foreground=[("selected", "#17243A")])

        shell = ctk.CTkFrame(self, fg_color="transparent")
        shell.pack(fill="both", expand=True)
        shell.grid_rowconfigure(0, weight=1)
        shell.grid_columnconfigure(1, weight=1)

        self.sidebar = ctk.CTkFrame(shell, width=205, corner_radius=0,
                                    fg_color=("#17243A", "#101827"))
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.grid_propagate(False)
        sidebar = self.sidebar
        ctk.CTkLabel(sidebar, text="IPSGM",
                     font=ctk.CTkFont(size=27, weight="bold"),
                     text_color="#FFFFFF").pack(anchor="w", padx=18, pady=(22, 0))
        ctk.CTkLabel(sidebar, text="MEET MANAGEMENT · 2026–27",
                     font=ctk.CTkFont(size=9), text_color="#AAB7CA").pack(
                         anchor="w", padx=18, pady=(2, 18))

        self.nav_buttons = []
        def nav(label, callback):
            button = ctk.CTkButton(
                sidebar, text=label, command=callback, anchor="w", height=38,
                corner_radius=8, fg_color="transparent",
                hover_color=("#2A3B57", "#25344C"), text_color="#E8EEF7",
            )
            button.pack(fill="x", padx=9, pady=2)
            self.nav_buttons.append(button)

        nav("Import Data", self.open_import_center)
        nav("Student Management", self.open_student_management)
        nav("Chest Number Allocator", self.open_chest_number_allocator)
        nav("Staff Management", self.open_staff_management)
        nav("Money Calculator", self.open_fee_summary)
        nav("Room Allocation", self.open_room_management)
        nav("Points Entry", self.open_event_results)
        nav("Winners & Results", self.open_event_results)
        nav("College Details", lambda: self.search_entry.focus_set())
        nav("Database Backup & Restore", self.manage_database_backup)
        nav("Clear All Data", self.clear_all_data)
        ctk.CTkLabel(sidebar, text="OFFLINE DESKTOP\nSQLite · Local data",
                     justify="left", text_color="#AAB7CA").pack(
                         side="bottom", anchor="w", padx=18, pady=18)

        content = ctk.CTkFrame(shell, fg_color="transparent")
        content.grid(row=0, column=1, sticky="nsew", padx=18, pady=16)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(content, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        top.grid_columnconfigure(0, weight=1)
        self.dashboard_title = ctk.CTkLabel(
            top, text="Meet Control Centre",
            font=ctk.CTkFont(size=26, weight="bold"))
        self.dashboard_title.grid(row=0, column=0, sticky="w")
        self.add_points_button = ctk.CTkButton(
            top, text="ADD POINTS", command=self.open_event_results,
            width=145, height=39, corner_radius=9,
            font=ctk.CTkFont(size=12, weight="bold"))
        self.add_points_button.grid(row=0, column=2, sticky="e", padx=(8, 0))
        self.meet_subtitle = ctk.CTkLabel(
            top, text="29th Inter Polytechnic Sports & Games Meet",
            text_color=("gray40", "gray70"))
        self.meet_subtitle.grid(row=0, column=1, sticky="e")

        cards = ctk.CTkFrame(content, fg_color="transparent")
        cards.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        self.stat_cards = []
        self.college_stat = self._stat_card(cards, "COLLEGES", "0", 0)
        self.student_stat = self._stat_card(cards, "STUDENTS", "0", 1)
        self.staff_stat = self._stat_card(cards, "STAFF", "0", 2)
        self.assignment_stat = self._stat_card(cards, "EVENT ENTRIES", "0", 3)
        self.result_stat = self._stat_card(cards, "RESULT AWARDS", "0", 4)

        body = ctk.CTkFrame(content, fg_color="transparent")
        self.dashboard_body = body
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)

        left = ctk.CTkFrame(body)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)
        toolbar = ctk.CTkFrame(left, fg_color="transparent")
        toolbar.grid(row=0, column=0, sticky="ew", padx=12, pady=12)
        toolbar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(toolbar, text="Participating Colleges",
                     font=ctk.CTkFont(size=18, weight="bold")).grid(
                         row=0, column=0, sticky="w")
        self.search_entry = ctk.CTkEntry(
            toolbar, placeholder_text="Search colleges…", width=220)
        self.search_entry.grid(row=0, column=1, sticky="e")
        self.search_entry.bind("<KeyRelease>", lambda _event: self.refresh_colleges())

        table_frame = ctk.CTkFrame(left)
        table_frame.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_columnconfigure(0, weight=1)
        columns = ("code", "name", "district", "strength", "contact", "phone")
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings",
                                  height=12)
        headings = {
            "code": ("Code", 85), "name": ("College", 220),
            "district": ("District", 120), "strength": ("Imported Strength (Students + Staff)", 245),
            "contact": ("Coordinator", 140), "phone": ("Phone", 115),
        }
        for column, (label, width) in headings.items():
            self.table.heading(column, text=label)
            self.table.column(column, width=width, minwidth=60,
                              anchor="w", stretch=True)
        vertical = ttk.Scrollbar(table_frame, orient="vertical",
                                 command=self.table.yview)
        horizontal = ttk.Scrollbar(table_frame, orient="horizontal",
                                   command=self.table.xview)
        self.table.configure(yscrollcommand=vertical.set,
                             xscrollcommand=horizontal.set)
        self.table.grid(row=0, column=0, sticky="nsew", padx=(7, 0), pady=(7, 0))
        vertical.grid(row=0, column=1, sticky="ns", padx=(0, 7), pady=(7, 0))
        horizontal.grid(row=1, column=0, sticky="ew", padx=(7, 0), pady=(0, 7))
        self.table.bind("<<TreeviewSelect>>", self.on_select)

        editor = ctk.CTkFrame(body, width=290)
        self.college_editor = editor
        editor.grid(row=0, column=1, sticky="ns")
        editor.grid_propagate(False)
        editor.grid_rowconfigure(0, weight=1)
        editor.grid_columnconfigure(0, weight=1)

        # Keep the College Details panel usable on short screens and when
        # additional form fields are added: the panel scrolls independently.
        details_scroll = ctk.CTkScrollableFrame(
            editor, orientation="vertical", corner_radius=8)
        details_scroll.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        details_scroll.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(details_scroll, text="College Details",
                     font=ctk.CTkFont(size=18, weight="bold")).pack(
                         anchor="w", padx=10, pady=(10, 2))
        ctk.CTkLabel(
            details_scroll, text="Use the details supplied by the institution.",
            wraplength=245, justify="left",
            text_color=("gray40", "gray70")).pack(
                anchor="w", padx=10, pady=(0, 8))
        self.entries = {}
        for key, label in COLLEGE_FORM_FIELDS:
            ctk.CTkLabel(details_scroll, text=label).pack(
                anchor="w", padx=10, pady=(6, 1))
            entry = ctk.CTkEntry(details_scroll, placeholder_text=label, height=34)
            entry.pack(fill="x", padx=10)
            self.entries[key] = entry
        ctk.CTkButton(details_scroll, text="Save College", command=self.save_college,
                      height=38).pack(fill="x", padx=10, pady=(14, 5))
        ctk.CTkButton(
            details_scroll, text="Clear Form", command=self.clear_form, height=34,
            fg_color=("gray75", "gray25"),
            text_color=("gray10", "gray95")).pack(fill="x", padx=10, pady=4)
        ctk.CTkButton(
            details_scroll, text="Deactivate Selected", command=self.deactivate_selected,
            height=34, fg_color="#9B3B45",
            hover_color="#7C2E36").pack(fill="x", padx=10, pady=4)
        ctk.CTkLabel(
            details_scroll,
            text="Selecting a college loads its details for editing. Deactivation preserves historical records.",
            wraplength=245, justify="left",
            text_color=("gray40", "gray70")).pack(
                anchor="w", padx=10, pady=(10, 8))

        # Reflow panels and cards at breakpoints as the user resizes the
        # window or moves it between monitors.
        self.bind("<Configure>", self._on_dashboard_resize, add="+")
        self.after(100, self._apply_responsive_layout)

    def _on_dashboard_resize(self, event):
        if event.widget is self:
            self._apply_responsive_layout()

    def _apply_responsive_layout(self):
        if not self.winfo_exists() or not hasattr(self, "stat_cards"):
            return
        width = self.winfo_width()
        compact = width < 1050
        narrow = width < 850

        sidebar_width = 145 if narrow else (175 if compact else 205)
        self.sidebar.configure(width=sidebar_width)
        self.dashboard_title.configure(
            font=ctk.CTkFont(size=21 if narrow else (23 if compact else 26)))
        self.search_entry.configure(width=155 if narrow else (185 if compact else 220))
        self.add_points_button.configure(width=112 if narrow else 145)

        # Five cards on wide screens; a two-column grid on compact screens.
        for index, card in enumerate(self.stat_cards):
            card.grid_forget()
            columns = 2 if compact else 5
            row, column = divmod(index, columns)
            card.grid(row=row, column=column, sticky="ew",
                      padx=(0 if column == 0 else 7, 0), pady=4)
        for column in range(5):
            self.stat_cards[0].master.grid_columnconfigure(
                column, weight=1 if (not compact or column < 2) else 0)

        body = self.dashboard_body
        editor = self.college_editor
        if compact:
            body.grid_columnconfigure(0, weight=1)
            body.grid_columnconfigure(1, weight=0)
            body.grid_rowconfigure(0, weight=3)
            body.grid_rowconfigure(1, weight=2)
            editor.grid_forget()
            editor.grid(row=1, column=0, sticky="ew", pady=(10, 0))
            editor.configure(width=max(280, width - sidebar_width - 55))
        else:
            body.grid_columnconfigure(0, weight=1)
            body.grid_columnconfigure(1, weight=0)
            body.grid_rowconfigure(0, weight=1)
            body.grid_rowconfigure(1, weight=0)
            editor.grid_forget()
            editor.grid(row=0, column=1, sticky="ns")
            editor.configure(width=290)

    def _stat_card(self, parent, label, value, column):
        card = ctk.CTkFrame(parent, height=82)
        card.grid_propagate(False)
        ctk.CTkLabel(
            card, text=label, font=ctk.CTkFont(size=10, weight="bold"),
            text_color=("gray45", "gray65")).pack(
                anchor="w", padx=13, pady=(10, 0))
        number = ctk.CTkLabel(
            card, text=value, font=ctk.CTkFont(size=24, weight="bold"))
        number.pack(anchor="w", padx=13)
        self.stat_cards.append(card)
        return number

    def open_import_center(self):
        ImportCenterWindow(self)

    def open_student_management(self):
        StudentManagementWindow(self)

    def open_chest_number_allocator(self):
        ChestNumberAllocatorWindow(self)

    def open_event_preferences(self):
        EventPreferenceReviewWindow(self)

    def open_staff_management(self):
        StaffManagementWindow(self)

    def open_fee_summary(self):
        FeeSummaryWindow(self)

    def open_payment_management(self):
        PaymentManagementWindow(self)

    def open_room_management(self):
        RoomManagementWindow(self)

    def open_event_results(self):
        EventResultsWindow(self)

    def inspect_excel_workbook(self):
        path = filedialog.askopenfilename(
            parent=self,
            title="Select a STUDENTS Excel file (one data type per file)",
            filetypes=[("Excel workbooks", "*.xlsx *.xlsm"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            result = ParticipantWorkbookParser().inspect(path)
        except Exception as exc:
            messagebox.showerror("Workbook inspection failed", str(exc), parent=self)
            return

        # This screen imports STUDENTS only. Do not offer unrelated worksheets
        # (e.g. Colleges, Rooms, Money, Points) as participant tables.
        required_student_fields = {"participant_name", "pin_number"}
        usable_sheets = [
            sheet for sheet in result["sheets"]
            if sheet.get("source_columns")
            and required_student_fields.issubset({
                item.get("target_field") for item in sheet.get("mappings", [])
            })
        ]
        if not usable_sheets:
            messagebox.showwarning("Wrong Excel file", "This import action accepts STUDENTS data only. Select a Students Excel file with both Participant Name and PIN columns. Do not select the Colleges, Staff, Rooms, Money or Points files here.", parent=self)
            return

        dialog = ctk.CTkToplevel(self)
        self.withdraw()
        dialog.protocol("WM_DELETE_WINDOW", lambda: (dialog.destroy(), self.deiconify(), self.lift()))
        dialog.title(f"Map Participant Columns - {result['file_name']}")
        fit_window(dialog, 1100, 780, 560, 420)
        dialog.grab_set()

        dialog_content = ctk.CTkScrollableFrame(dialog, fg_color="transparent")
        dialog_content.pack(fill="both", expand=True)
        top_bar = ctk.CTkFrame(dialog_content, fg_color="transparent")
        top_bar.pack(fill="x", padx=18, pady=(10, 4))
        ctk.CTkButton(
            top_bar, text="← Back to Dashboard",
            command=lambda: (dialog.destroy(), self.deiconify(), self.lift()),
            width=175, height=34, fg_color="gray",
        ).pack(side="left")
        ctk.CTkLabel(
            top_bar, text="Import Students from Excel",
            font=ctk.CTkFont(size=21, weight="bold"),
        ).pack(side="right")
        ctk.CTkLabel(dialog_content, text="Map the spreadsheet columns and review the rows. College Name or College Code columns in Excel automatically identify the owning college row by row. The selected source college is only a fallback when neither is present.", wraplength=1040).pack(anchor="w", padx=18, pady=(0, 12))

        sheet_bar = ctk.CTkFrame(dialog_content, fg_color="transparent")
        sheet_bar.pack(fill="x", padx=18, pady=(0, 8))
        ctk.CTkLabel(sheet_bar, text="Worksheet").pack(side="left", padx=(0, 10))
        sheet_names = [sheet["sheet"] for sheet in usable_sheets]
        selected_sheet = tk.StringVar(value=sheet_names[0])
        sheet_picker = ctk.CTkOptionMenu(sheet_bar, values=sheet_names, variable=selected_sheet, width=260)
        sheet_picker.pack(side="left")

        college_bar = ctk.CTkFrame(dialog_content, fg_color="transparent")
        college_bar.pack(fill="x", padx=18, pady=(0, 8))
        ctk.CTkLabel(college_bar, text="Fallback college (used only when Excel has no College Name or Code)").pack(side="left", padx=(0, 10))
        college_rows = self.colleges.list_colleges()
        college_options = {
            f"{row['college_code']} · {row['name']}": row["id"] for row in college_rows
        }
        college_var = tk.StringVar(value=next(iter(college_options), "No active colleges"))
        college_picker = ctk.CTkOptionMenu(
            college_bar, values=list(college_options) or ["No active colleges"],
            variable=college_var, width=360,
            state="normal" if college_options else "disabled",
        )
        college_picker.pack(side="left")
        latest_validation = {"data": None, "sheet": None}

        mapping_frame = ctk.CTkScrollableFrame(dialog_content, height=300)
        mapping_frame.pack(fill="x", padx=18, pady=6)
        preview_box = ctk.CTkTextbox(dialog_content, height=270)
        preview_box.pack(fill="both", expand=True, padx=18, pady=(8, 10))
        controls = ctk.CTkFrame(dialog_content, fg_color="transparent")
        controls.pack(fill="x", padx=18, pady=(0, 16))

        selectors = {}

        def selected_data():
            return next(sheet for sheet in usable_sheets if sheet["sheet"] == selected_sheet.get())

        def apply_sheet_gender(records):
            sheet_name = str(selected_data()["sheet"]).strip().casefold()
            default_gender = "Male" if sheet_name.startswith("boys") else "Female" if sheet_name.startswith("girls") else None
            if default_gender:
                for record in records:
                    if not record.get("gender"):
                        record["gender"] = default_gender
            return records

        def build_mapping_rows():
            for child in mapping_frame.winfo_children():
                child.destroy()
            selectors.clear()
            sheet = selected_data()
            ctk.CTkLabel(mapping_frame, text="Source column", font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, sticky="w", padx=8, pady=6)
            ctk.CTkLabel(mapping_frame, text="Map to participant field", font=ctk.CTkFont(weight="bold")).grid(row=0, column=1, sticky="w", padx=8, pady=6)
            suggestions = {item["source_header"]: item for item in sheet.get("mappings", [])}
            default_fields_used = set()
            for row_index, column in enumerate(sheet["source_columns"], start=1):
                header = str(column["header"]).strip() or f"Unnamed column {column['index'] + 1}"
                ctk.CTkLabel(mapping_frame, text=header, width=360, anchor="w").grid(row=row_index, column=0, sticky="w", padx=8, pady=5)
                suggestion = suggestions.get(column["header"], {})
                suggested_field = suggestion.get("target_field", "")
                if suggested_field in default_fields_used:
                    suggested_field = ""
                if suggested_field:
                    default_fields_used.add(suggested_field)
                default = FIELD_LABELS.get(suggested_field, "Ignore column")
                options = ["Ignore column"] + list(FIELD_LABELS.values())
                variable = tk.StringVar(value=default)
                picker = ctk.CTkOptionMenu(mapping_frame, values=options, variable=variable, width=260)
                picker.grid(row=row_index, column=1, sticky="w", padx=8, pady=5)
                selectors[int(column["index"])] = variable
            mapping_frame.grid_columnconfigure(0, weight=1)

        def current_mapping():
            reverse = {label: field for field, label in FIELD_LABELS.items()}
            return {index: reverse.get(variable.get(), "") for index, variable in selectors.items()}

        def validate_preview():
            sheet = selected_data()
            try:
                records = apply_sheet_gender(ParticipantMappingService().map_rows(sheet["source_rows"], current_mapping()))
            except ValueError as exc:
                messagebox.showerror("Mapping error", str(exc), parent=dialog)
                return
            result_data = ParticipantDataValidator().validate(records)
            latest_validation["data"] = result_data
            latest_validation["sheet"] = sheet["sheet"]
            summary = result_data["summary"]
            preview_box.configure(state="normal")
            preview_box.delete("1.0", "end")
            preview_box.insert("end", f"WORKSHEET: {sheet['sheet']}\n")
            preview_box.insert("end", f"Detected header row: {sheet['header_row']}\n")
            preview_box.insert("end", f"Records: {summary['total']} | Valid: {summary['valid']} | Invalid: {summary['invalid']} | Warnings: {summary['warnings']}\n\n")
            for number, item in enumerate(result_data["records"][:30], start=1):
                preview_box.insert("end", f"{number}. [{item['status'].upper()}] {item['record']}\n")
                for error in item["errors"]:
                    preview_box.insert("end", f"   ERROR: {error}\n")
                for warning in item["warnings"]:
                    preview_box.insert("end", f"   REVIEW: {warning}\n")
            if summary["total"] > 30:
                preview_box.insert("end", f"\nShowing first 30 of {summary['total']} records.\n")
            preview_box.insert("end", "\nValid rows can be imported after you select the owning college. Existing PINs will be skipped.\n")
            preview_box.configure(state="disabled")

        model_bar = ctk.CTkFrame(dialog_content, fg_color="transparent")
        model_bar.pack(fill="x", padx=18, pady=(0, 8))
        model_id = "ggml-org/Qwen3.5-0.8B-GGUF"
        ai_status = ctk.CTkLabel(model_bar, text="Optional · local AI suggestions")
        ai_status.pack(side="left", padx=10)

        def request_ai_suggestions():
            sheet = selected_data()
            columns = sheet["source_columns"]
            rows = sheet["source_rows"][:5]
            ai_settings = load_ai_settings()
            if not ai_settings.get("enabled", True):
                messagebox.showinfo("AI Assistant disabled", "Enable AI-assisted column mapping in AI Assistant Settings first.", parent=dialog)
                return
            model_id = ai_settings["model"]
            ai_status.configure(text=f"Asking local model: {model_id}…")
            ai_button.configure(state="disabled")

            def worker():
                try:
                    assistant = LocalMappingAssistant(endpoint=ai_settings['endpoint'], timeout=int(ai_settings['timeout_seconds']))
                    suggestions = assistant.suggest(columns, rows, model_id)
                    dialog.after(0, lambda: apply_ai_suggestions(suggestions))
                except LocalModelError as exc:
                    error_message = str(exc)
                    dialog.after(0, lambda message=error_message: ai_failed(message))
                except Exception as exc:
                    error_message = f"Unexpected AI error: {exc}"
                    dialog.after(0, lambda message=error_message: ai_failed(message))

            def apply_ai_suggestions(suggestions):
                used_fields = set()
                applied = 0
                reverse = {field: label for field, label in FIELD_LABELS.items()}
                for item in suggestions:
                    field = item["target_field"]
                    if item["confidence"] < 0.72 or field in used_fields:
                        continue
                    variable = selectors.get(item["index"])
                    if variable is None:
                        continue
                    variable.set(reverse[field])
                    used_fields.add(field)
                    applied += 1
                ai_status.configure(text=f"AI suggested {applied} mappings · review them")
                ai_button.configure(state="normal")
                validate_preview()

            def ai_failed(message):
                ai_status.configure(text="AI unavailable · automation still works")
                ai_button.configure(state="normal")
                messagebox.showwarning("Local AI unavailable", message, parent=dialog)

            threading.Thread(target=worker, daemon=True).start()

        ai_button = ctk.CTkButton(model_bar, text="AI Suggest", command=request_ai_suggestions, width=110)
        ai_button.pack(side="left", padx=6)
        ctk.CTkButton(controls, text="Validate Preview", command=validate_preview, width=150).pack(side="left")

        def import_valid_rows():
            college_id = college_options.get(college_var.get())
            # Rebuild from current selectors so changed mappings cannot import a stale preview.
            try:
                current_records = apply_sheet_gender(ParticipantMappingService().map_rows(
                    selected_data()["source_rows"], current_mapping()
                ))
                validation = ParticipantDataValidator().validate(current_records)
                latest_validation["data"] = validation
                latest_validation["sheet"] = selected_data()["sheet"]
            except ValueError as exc:
                messagebox.showerror("Mapping error", str(exc), parent=dialog)
                return
            has_row_college = any(
                item["record"].get("college_code") or item["record"].get("college_name")
                for item in validation["records"])
            if college_id is None and not has_row_college:
                messagebox.showwarning(
                    "Select fallback college",
                    "This Excel file has no College Name or College Code values. Select a fallback college.",
                    parent=dialog)
                return
            valid_records = [item["record"] for item in validation["records"] if not item["errors"]]
            invalid_count = validation["summary"]["invalid"]
            if not valid_records:
                messagebox.showwarning("Nothing to import", "This worksheet has no valid participant rows.", parent=dialog)
                return
            warnings = validation["summary"]["warnings"]
            confirmed = messagebox.askyesno(
                "Confirm participant import",
                f"Fallback college: {college_var.get()}\nWorksheet: {selected_data()['sheet']}\n"
                f"Valid rows: {len(valid_records)}\nInvalid rows skipped: {invalid_count}\n"
                f"Rows with warnings: {warnings}\n\n"
                "College Name or College Code from each Excel row takes priority. The fallback college is used only when both are missing. Existing PINs will be skipped. Import?",
                parent=dialog,
            )
            if not confirmed:
                return
            try:
                outcomes = []
                with get_connection() as connection:
                    grouped = {}
                    invalid_by_college = {}
                    for item in validation["records"]:
                        record = item["record"]
                        code = str(record.get("college_code") or "").strip()
                        name = " ".join(str(record.get("college_name") or "").split())
                        target_college_id = college_id
                        college_row = None
                        if code:
                            college_row = connection.execute(
                                "SELECT id, name FROM colleges WHERE upper(trim(college_code))=upper(?) AND is_active=1",
                                (code,),
                            ).fetchone()
                            if college_row is None:
                                raise ValueError(f"College Code '{code}' does not match an active college. Import cancelled; no rows were saved.")
                        elif name:
                            matches = connection.execute(
                                "SELECT id, name FROM colleges WHERE lower(trim(name))=lower(?) AND is_active=1",
                                (name,),
                            ).fetchall()
                            if len(matches) != 1:
                                reason = "matches multiple active colleges" if matches else "was not found in the active college list"
                                raise ValueError(
                                    f"Excel College Name '{name}' {reason}. "
                                    "Import the Colleges sheet first or add College Code.")
                            college_row = matches[0]
                        if college_row is not None:
                            if name and " ".join(str(college_row["name"]).split()).casefold() != name.casefold():
                                raise ValueError(
                                    f"College Code '{code}' belongs to '{college_row['name']}', "
                                    f"but this row says '{name}'. Import cancelled.")
                            target_college_id = int(college_row["id"])
                        if target_college_id is None:
                            raise ValueError(
                                "A row has no College Name or College Code and no fallback college was selected.")
                        if item["errors"]:
                            invalid_by_college[target_college_id] = invalid_by_college.get(target_college_id, 0) + 1
                        else:
                            grouped.setdefault(target_college_id, []).append(record)
                    importer = ParticipantImportService(connection)
                    for target_college_id, records_for_college in grouped.items():
                        outcomes.append(importer.import_records(
                            college_id=target_college_id,
                            source_file=result["file_name"],
                            source_sheet=selected_data()["sheet"],
                            records=records_for_college,
                            invalid_count=invalid_by_college.get(target_college_id, 0),
                        ))
                inserted = sum(item["inserted"] for item in outcomes)
                duplicates = sum(len(item["duplicates"]) for item in outcomes)
                invalid_saved = sum(item["invalid"] for item in outcomes)
                matched = sum(item["event_preferences"]["matched"] for item in outcomes)
                unmatched = sum(item["event_preferences"]["unmatched"] for item in outcomes)
                batch_ids = ", ".join(item["batch_id"] for item in outcomes)
                messagebox.showinfo(
                    "Import completed",
                    f"Inserted: {inserted}\nExisting PINs skipped: {duplicates}\n"
                    f"Invalid rows skipped: {invalid_count}\nEvent choices matched: {matched}\n"
                    f"Event choices need review: {unmatched}\nImport batches: {batch_ids or 'None'}",
                    parent=dialog,
                )
                preview_box.configure(state="normal")
                preview_box.insert("end", f"\nIMPORT COMPLETE · {inserted} inserted · {duplicates} duplicates skipped · {invalid_count} invalid skipped\n")
                preview_box.configure(state="disabled")
                import_button.configure(state="disabled")
            except Exception as exc:
                messagebox.showerror(
                    "Import failed",
                    f"No partial import was retained. Details: {exc}",
                    parent=dialog,
                )

        import_button = ctk.CTkButton(controls, text="Import Valid Rows", command=import_valid_rows, width=160)
        import_button.pack(side="left", padx=8)
        sheet_picker.configure(command=lambda _value: (build_mapping_rows(), validate_preview()))
        build_mapping_rows()
        validate_preview()

    def clear_all_data(self):
        if not messagebox.askyesno(
            "Clear all application data",
            "This permanently deletes colleges, students, staff, event assignments, chest numbers, payments, rooms, and results. The official event catalogue and fee rules will remain. Create a database backup first if you may need this data. Continue?",
            icon="warning", parent=self,
        ):
            return
        if not messagebox.askyesno(
            "Confirm permanent deletion",
            "There is no undo. Delete ALL operational records now?",
            icon="warning", parent=self,
        ):
            return
        try:
            with get_connection() as connection:
                connection.execute("PRAGMA foreign_keys=OFF")
                tables = [
                    row["name"] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                ]
                preserved = {
                    "schema_migrations", "competition_levels", "events",
                    "event_participation_limits", "college_category_limits",
                    "fee_rules",
                }
                for table in tables:
                    if table not in preserved:
                        safe_name = table.replace('"', '""')
                        connection.execute(f'DELETE FROM "{safe_name}"')
                connection.execute("PRAGMA foreign_keys=ON")
            self.refresh_colleges()
            messagebox.showinfo(
                "Data cleared",
                "All operational data has been cleared. The event catalogue and fee rules were preserved.",
                parent=self,
            )
        except Exception as exc:
            messagebox.showerror("Clear data failed", str(exc), parent=self)

    def manage_database_backup(self):
        dialog = ctk.CTkToplevel(self)
        dialog.title("Database Backup & Restore")
        fit_window(dialog, 520, 280, 420, 240)
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()

        ctk.CTkLabel(
            dialog, text="Database Backup & Restore",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).pack(anchor="w", padx=22, pady=(22, 6))
        ctk.CTkLabel(
            dialog,
            text=f"Active database: {get_database_path()}",
            wraplength=470, justify="left", text_color=("gray35", "gray70"),
        ).pack(anchor="w", padx=22, pady=(0, 18))

        def create_backup():
            from datetime import datetime
            suggested = f"IPSGM-backup-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
            destination = filedialog.asksaveasfilename(
                parent=dialog, title="Save IPSGM database backup",
                initialfile=suggested,
                filetypes=[("SQLite database", "*.sqlite3"), ("All files", "*.*")],
                defaultextension=".sqlite3",
            )
            if not destination:
                return
            try:
                result = DatabaseBackupService().create_backup(destination)
                messagebox.showinfo(
                    "Backup completed",
                    f"Verified backup saved to:\n{result}",
                    parent=dialog,
                )
            except Exception as exc:
                messagebox.showerror("Backup failed", str(exc), parent=dialog)

        def restore_backup():
            source = filedialog.askopenfilename(
                parent=dialog, title="Select IPSGM database backup",
                filetypes=[("SQLite database", "*.sqlite3 *.db"), ("All files", "*.*")],
            )
            if not source:
                return
            if not messagebox.askyesno(
                "Confirm database restore",
                "Restoring replaces the current IPSGM database. A verified safety backup "
                "of the current database will be created automatically first. "
                "Close other IPSGM windows and continue?",
                parent=dialog,
            ):
                return
            try:
                safety = DatabaseBackupService().restore_backup(source)
                dialog.destroy()
                self.refresh_colleges()
                messagebox.showinfo(
                    "Restore completed",
                    f"Database restored successfully.\n\n"
                    f"Previous database safety copy:\n{safety}",
                    parent=self,
                )
            except Exception as exc:
                messagebox.showerror("Restore failed", str(exc), parent=dialog)

        actions = ctk.CTkFrame(dialog, fg_color="transparent")
        actions.pack(fill="x", padx=22, pady=(0, 18))
        ctk.CTkButton(
            actions, text="Create Backup", command=create_backup, height=42,
        ).pack(fill="x", pady=5)
        ctk.CTkButton(
            actions, text="Restore Backup", command=restore_backup,
            height=42, fg_color="#A23B3B", hover_color="#842D2D",
        ).pack(fill="x", pady=5)
        ctk.CTkButton(
            dialog, text="Close", command=dialog.destroy, fg_color="gray",
        ).pack(anchor="e", padx=22, pady=(0, 14))

    def _form_data(self):
        return {key: entry.get() for key, entry in self.entries.items()}

    def _set_form(self, data):
        for key, entry in self.entries.items():
            entry.delete(0, "end")
            entry.insert(0, data.get(key) or "")

    def clear_form(self):
        self.selected_college_id = None
        self._set_form({})
        for item in self.table.selection():
            self.table.selection_remove(item)

    def save_college(self):
        data = self._form_data()
        try:
            if self.selected_college_id is None:
                self.colleges.create_college(data)
                message = "College created successfully."
            else:
                self.colleges.update_college(self.selected_college_id, data)
                message = "College updated successfully."
            self.clear_form()
            self.refresh_colleges()
            messagebox.showinfo("IPSGM", message, parent=self)
        except ValueError as exc:
            messagebox.showerror("Validation error", str(exc), parent=self)
        except Exception:
            messagebox.showerror("Database error", "Could not save the college. Check the application log.", parent=self)

    def refresh_colleges(self):
        if not hasattr(self, "table"):
            return
        query = self.search_entry.get() if hasattr(self, "search_entry") else ""
        try:
            rows = self.colleges.list_colleges(query)
            with get_connection() as connection:
                strength_rows = connection.execute(
                    """SELECT c.id,
                              (SELECT COUNT(*) FROM students s WHERE s.college_id=c.id AND s.is_active=1) AS students,
                              (SELECT COUNT(*) FROM staff_members f WHERE f.college_id=c.id AND f.is_active=1) AS staff
                       FROM colleges c WHERE c.is_active=1"""
                ).fetchall()
            imported_strength = {
                int(item["id"]): (int(item["students"]), int(item["staff"]))
                for item in strength_rows
            }
            self.table.delete(*self.table.get_children())
            for row in rows:
                student_count, staff_count = imported_strength.get(int(row["id"]), (0, 0))
                self.table.insert("", "end", iid=str(row["id"]), values=(
                    row["college_code"], row["name"], row["district"] or "",
                    f"{student_count} students + {staff_count} staff = {student_count + staff_count}",
                    row["contact_person"] or "", row["contact_phone"] or "",
                ))
            with get_connection() as connection:
                students = connection.execute(
                    "SELECT COUNT(*) FROM students WHERE is_active=1"
                ).fetchone()[0]
                staff = connection.execute(
                    "SELECT COUNT(*) FROM staff_members WHERE is_active=1"
                ).fetchone()[0]
                assignments = connection.execute("SELECT COUNT(*) FROM event_assignments WHERE is_active=1").fetchone()[0]
                awards = connection.execute("SELECT COUNT(*) FROM event_result_entries").fetchone()[0]
            self.college_stat.configure(text=str(len(rows)))
            self.student_stat.configure(text=str(students))
            self.staff_stat.configure(text=str(staff))
            self.assignment_stat.configure(text=str(assignments))
            self.result_stat.configure(text=str(awards))
        except Exception:
            messagebox.showerror("Database error", "Could not load dashboard data. Check the application log.", parent=self)

    def on_select(self, _event=None):
        selection = self.table.selection()
        if not selection:
            return
        college_id = int(selection[0])
        row = self.colleges.get_college(college_id)
        if row:
            self.selected_college_id = college_id
            self._set_form(row)

    def deactivate_selected(self):
        selection = self.table.selection()
        if not selection:
            messagebox.showwarning("Select a college", "Select a college from the table first.", parent=self)
            return
        if not messagebox.askyesno("Confirm deactivation", "Deactivate this college? Its records will be retained.", parent=self):
            return
        try:
            self.colleges.deactivate_college(int(selection[0]))
            self.clear_form()
            self.refresh_colleges()
        except ValueError as exc:
            messagebox.showerror("Unable to deactivate", str(exc), parent=self)
