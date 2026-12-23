from __future__ import annotations

import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import customtkinter as ctk
from openpyxl import load_workbook

from ipsgm.config import get_data_dir
from ipsgm.database.connection import get_connection
from ipsgm.services.local_mapping_assistant import LocalMappingAssistant, LocalModelError
from ipsgm.services.participant_data_validator import ParticipantDataValidator
from ipsgm.services.participant_import_service import ParticipantImportService
from ipsgm.services.participant_workbook_parser import ParticipantWorkbookParser
from ipsgm.ui.ai_settings import load_ai_settings
from ipsgm.ui.window_utils import fit_window


DATASET_LABELS = {
    "colleges": "Colleges", "students": "Students", "staff": "Staff",
    "rooms": "Rooms", "points": "Points", "unknown": "Unknown / skip",
}
REQUIRED_FIELDS = {
    "colleges": {"college_code", "name"},
    "students": {"pin_number", "participant_name"},
    "staff": {"full_name", "staff_code"},
    # Room imports always use the configured host college (Andhra Polytechnic, Kakinada).
    # The workbook only needs to provide room number and capacity.
    "rooms": {"room_number", "capacity"},
    "points": {"college_code", "pin_number", "event_name", "score"},
}
IMPORT_ORDER = {"colleges": 0, "students": 1, "staff": 2, "rooms": 3, "points": 4}


class AllInOneWorkbookWindow(ctk.CTkToplevel):
    """AI-assisted multi-sheet workbook classification, mapping, review and import."""

    def __init__(self, master, handlers, expected_dataset=None, form_profile=None, gender_profile=None):
        super().__init__(master)
        self.handlers = handlers
        self.expected_dataset = expected_dataset
        self.form_profile = form_profile
        self.gender_profile = gender_profile
        self.master_app = handlers.master_app
        self.result = None
        self.path = None
        self.workbook_default_college = None
        self.sheet_results = []
        self.include_vars = {}
        profile_labels = {
            "combined_boys": "Games + Athletics · Boys",
            "combined_girls": "Games + Athletics · Girls",
            "games_boys": "Games + Athletics · Boys", "games_girls": "Games + Athletics · Girls",
            "staff_men": "Staff · Men",
            "staff_women": "Staff · Women", "college": "Colleges", "room": "Rooms",
        }
        self.form_label = profile_labels.get(form_profile)
        self.title(
            f"IPSGM · {self.form_label or DATASET_LABELS[expected_dataset]} Import"
            if expected_dataset else "IPSGM · All-in-One Excel Import")
        # Keep import previews windowed and resizable; long content scrolls inside.
        fit_window(self, width=1180, height=780, min_width=820, min_height=600)
        self.configure(fg_color=("#F4F6FA", "#111827"))
        self.transient(master)

        self.content = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.content.pack(fill="both", expand=True, padx=8, pady=8)
        header = ctk.CTkFrame(self.content, fg_color="transparent")
        header.pack(fill="x", padx=18, pady=(10, 4))
        ctk.CTkButton(
            header, text="← Back to Import Centre", command=self.destroy,
            width=190, height=34, fg_color="gray"
        ).pack(side="left")
        ctk.CTkLabel(
            header,
            text=f"{self.form_label or DATASET_LABELS[expected_dataset]} Excel Import"
            if expected_dataset else "All-in-One Excel Import",
            font=ctk.CTkFont(size=24, weight="bold")).pack(side="right")
        intro = (
            f"Choose the {self.form_label or DATASET_LABELS[expected_dataset]} worksheet. Its official IPSGM columns are detected automatically; review the actual participant rows and event selections before importing."
            if form_profile else
            "Choose one workbook containing official IPSGM worksheets. Combined Games + Athletics forms for boys and girls, plus staff sheets, are detected automatically and reviewed together before import."
            if not expected_dataset else
            f"Choose the {DATASET_LABELS[expected_dataset]} worksheet and review the detected records before importing."
        )
        ctk.CTkLabel(
            self.content, text=intro, wraplength=980, justify="left",
        ).pack(anchor="w", padx=18, pady=(0, 8))

        # One competition-level choice applies to this entire workbook import.
        self.competition_level_var = tk.StringVar(value="REGIONAL")
        competition_row = ctk.CTkFrame(self.content, fg_color="transparent")
        competition_row.pack(fill="x", padx=18, pady=(0, 8))
        ctk.CTkLabel(competition_row, text="Import this data for:").pack(side="left", padx=(0, 10))
        ctk.CTkOptionMenu(
            competition_row,
            values=["REGIONAL", "STATE"],
            variable=self.competition_level_var,
            width=170,
        ).pack(side="left")

        self.college_choice_map = {"Use workbook / row college details": None}
        self.default_college_var = tk.StringVar(value="Use workbook / row college details")
        if expected_dataset in {"students", "staff"}:
            college_row = ctk.CTkFrame(self.content, fg_color="transparent")
            college_row.pack(fill="x", padx=18, pady=(0, 8))
            ctk.CTkLabel(
                college_row, text="College Name", font=ctk.CTkFont(weight="bold")
            ).grid(row=0, column=0, sticky="w", padx=(0, 12), pady=(0, 4))
            ctk.CTkLabel(
                college_row, text="College Code", font=ctk.CTkFont(weight="bold")
            ).grid(row=0, column=1, sticky="w", padx=(0, 12), pady=(0, 4))
            self.import_college_name_entry = ctk.CTkEntry(
                college_row, width=390, placeholder_text="Enter college name"
            )
            self.import_college_name_entry.grid(row=1, column=0, sticky="ew", padx=(0, 12))
            self.import_college_code_entry = ctk.CTkEntry(
                college_row, width=180, placeholder_text="Enter college code (e.g. 010)"
            )
            self.import_college_code_entry.grid(row=1, column=1, sticky="w")
            college_row.grid_columnconfigure(0, weight=1)
        else:
            college_row = ctk.CTkFrame(self.content, fg_color="transparent")
            college_row.pack(fill="x", padx=18, pady=(0, 8))
            ctk.CTkLabel(college_row, text="Source college:").pack(side="left", padx=(0, 10))
            try:
                with get_connection() as connection:
                    college_rows = connection.execute(
                        "SELECT college_code, name FROM colleges WHERE is_active=1 ORDER BY college_code"
                    ).fetchall()
                for college in college_rows:
                    label = f"{college['college_code']} · {college['name']}"
                    self.college_choice_map[label] = str(college["college_code"])
            except Exception:
                pass
            ctk.CTkOptionMenu(
                college_row, values=list(self.college_choice_map),
                variable=self.default_college_var, width=360,
            ).pack(side="left")
            ctk.CTkLabel(
                college_row, text="Selected college fills missing college values on every imported row.",
                text_color=("gray40", "gray70"),
            ).pack(side="left", padx=12)

        file_row = ctk.CTkFrame(self.content, fg_color="transparent")
        file_row.pack(fill="x", padx=18, pady=5)
        self.file_label = ctk.CTkLabel(file_row, text="No workbook selected", anchor="w")
        self.file_label.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(file_row, text="Choose Excel Workbook",
                      command=self.choose_file, width=190).pack(side="right")

        actions = ctk.CTkFrame(self.content, fg_color="transparent")
        actions.pack(fill="x", padx=18, pady=8)
        self.analyze_button = ctk.CTkButton(
            actions,
            text="Preview Selected Form" if form_profile else ("Analyze All Sheets with AI" if not expected_dataset else "Analyze Selected Worksheet"),
            command=self.analyze_workbook, width=210)
        self.analyze_button.pack(side="left")
        self.import_button = ctk.CTkButton(
            actions, text="Import Participants" if form_profile else "Import Selected Sheets",
            command=self.import_selected, width=190, state="disabled")
        self.import_button.pack(side="left", padx=8)
        self.status = ctk.CTkLabel(self.content, text="Select an .xlsx or .xlsm workbook.",
                                   anchor="w", justify="left", wraplength=980)
        self.status.pack(fill="x", padx=18, pady=(4, 10))
        self.review = ctk.CTkScrollableFrame(self.content, height=420)
        self.review.pack(fill="both", expand=True, padx=18, pady=(0, 18))

    @staticmethod
    def _read_workbook_college_details(path):
        """Read the key/value College Details sheet as the workbook fallback."""
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in workbook.worksheets:
                title = " ".join(sheet.title.casefold().replace("_", " ").split())
                if title not in {"college details", "college detail", "institution details"}:
                    continue
                values = {}
                for row in sheet.iter_rows(values_only=True):
                    if len(row) < 2 or row[0] is None:
                        continue
                    key = " ".join(str(row[0]).strip().casefold().replace("_", " ").split())
                    value = row[1]
                    if value is not None and str(value).strip():
                        values[key] = str(value).strip()
                code = values.get("college code") or values.get("code")
                name = values.get("college name") or values.get("name") or values.get("institution")
                if code and name:
                    return {"code": code, "name": name, "district": values.get("district")}
            return None
        finally:
            workbook.close()

    def choose_file(self):
        path = filedialog.askopenfilename(
            parent=self, title="Select all-in-one IPSGM workbook",
            filetypes=[("Excel workbooks", "*.xlsx *.xlsm")])
        if not path:
            return
        try:
            result = ParticipantWorkbookParser().inspect(path)
        except Exception as exc:
            messagebox.showerror("Workbook inspection failed", str(exc), parent=self)
            return
        self.path = path
        self.workbook_default_college = self._read_workbook_college_details(path)
        if not self.workbook_default_college and self.expected_dataset == "students":
            first_data_sheet = next(
                (sheet for sheet in result["sheets"] if sheet.get("source_columns")),
                None,
            )
            if first_data_sheet:
                form_details = self._read_form_college_details(path, first_data_sheet["sheet"])
                if form_details.get("name") or form_details.get("code"):
                    self.workbook_default_college = form_details
        if self.expected_dataset in {"students", "staff"}:
            details = self.workbook_default_college or {}
            self.import_college_name_entry.delete(0, "end")
            self.import_college_code_entry.delete(0, "end")
            if details.get("name"):
                self.import_college_name_entry.insert(0, details["name"])
            if details.get("code"):
                self.import_college_code_entry.insert(0, str(details["code"]))
        if self.workbook_default_college:
            details = self.workbook_default_college
            self.status.configure(
                text=f"Found {len(result['sheets'])} worksheets. Workbook college detected: {details.get('code', '')} · {details.get('name', '')}.")
        self.result = result
        self.sheet_results = []
        self.file_label.configure(text=Path(path).name)
        self.status.configure(
            text=f"Found {len(result['sheets'])} worksheets. Select the form worksheet and preview it." if self.form_profile else f"Found {len(result['sheets'])} worksheets. Press Analyze All Sheets with AI.")
        self.import_button.configure(state="disabled")
        for child in self.review.winfo_children():
            child.destroy()
        self.header_row_vars = {}
        self.sheet_choice = tk.StringVar(
            value=next((sheet["sheet"] for sheet in result["sheets"] if sheet.get("source_columns")),
                       result["sheets"][0]["sheet"] if result["sheets"] else "")
        )
        if self.expected_dataset:
            ctk.CTkLabel(
                self.review, text="Select the worksheet to import:",
                anchor="w", font=ctk.CTkFont(weight="bold")
            ).pack(fill="x", padx=12, pady=(8, 4))
            sheet_names = [sheet["sheet"] for sheet in result["sheets"]]
            self.sheet_picker = ctk.CTkOptionMenu(
                self.review, values=sheet_names or ["No worksheets"],
                variable=self.sheet_choice, width=360)
            self.sheet_picker.pack(anchor="w", padx=12, pady=(0, 10))
        if self.form_profile:
            ctk.CTkLabel(
                self.review,
                text="This form uses fixed IPSGM columns. No column mapping is required.",
                text_color=("gray35", "gray70"),
            ).pack(anchor="w", padx=12, pady=12)
            return
        ctk.CTkLabel(
            self.review, text="Worksheet header rows (change these if automatic detection is wrong):",
            anchor="w", font=ctk.CTkFont(weight="bold")
        ).pack(fill="x", padx=12, pady=(8, 4))
        for sheet in result["sheets"]:
            line = ctk.CTkFrame(self.review, fg_color="transparent")
            line.pack(fill="x", padx=8, pady=3)
            ctk.CTkLabel(line, text=sheet["sheet"], anchor="w").pack(side="left", fill="x", expand=True)
            detected_row = sheet.get("header_row") or 1
            variable = tk.StringVar(value=str(detected_row))
            self.header_row_vars[sheet["sheet"]] = variable
            ctk.CTkLabel(line, text="Header row #").pack(side="left", padx=(8, 4))
            ctk.CTkEntry(line, textvariable=variable, width=70).pack(side="left", padx=5)
        ctk.CTkButton(
            self.review, text="Apply Header Rows / Refresh Preview",
            command=self.apply_header_rows, width=260
        ).pack(anchor="e", padx=12, pady=10)

    def apply_header_rows(self):
        if not self.path:
            return
        try:
            overrides = {}
            for sheet_name, variable in self.header_row_vars.items():
                raw = variable.get().strip()
                if raw:
                    overrides[sheet_name] = int(raw)
            self.result = ParticipantWorkbookParser().inspect(
                self.path, header_row_overrides=overrides)
            self.status.configure(
                text="Header rows applied. Preview refreshed; now analyze the worksheets.")
            for child in self.review.winfo_children():
                child.destroy()
            self.header_row_vars = {}
            if self.expected_dataset:
                ctk.CTkLabel(
                    self.review, text="Select the worksheet to import:",
                    anchor="w", font=ctk.CTkFont(weight="bold")
                ).pack(fill="x", padx=12, pady=(8, 4))
                sheet_names = [sheet["sheet"] for sheet in self.result["sheets"]]
                if not hasattr(self, "sheet_choice"):
                    self.sheet_choice = tk.StringVar(value=sheet_names[0] if sheet_names else "")
                self.sheet_picker = ctk.CTkOptionMenu(
                    self.review, values=sheet_names or ["No worksheets"],
                    variable=self.sheet_choice, width=360)
                self.sheet_picker.pack(anchor="w", padx=12, pady=(0, 10))
            ctk.CTkLabel(
                self.review, text="Worksheet header rows (edit and apply again if needed):",
                anchor="w", font=ctk.CTkFont(weight="bold")
            ).pack(fill="x", padx=12, pady=(8, 4))
            for sheet in self.result["sheets"]:
                line = ctk.CTkFrame(self.review, fg_color="transparent")
                line.pack(fill="x", padx=8, pady=3)
                ctk.CTkLabel(line, text=sheet["sheet"], anchor="w").pack(side="left", fill="x", expand=True)
                variable = tk.StringVar(value=str(sheet.get("header_row") or 1))
                self.header_row_vars[sheet["sheet"]] = variable
                ctk.CTkLabel(line, text="Header row #").pack(side="left", padx=(8, 4))
                ctk.CTkEntry(line, textvariable=variable, width=70).pack(side="left", padx=5)
            ctk.CTkButton(
                self.review, text="Apply Header Rows / Refresh Preview",
                command=self.apply_header_rows, width=260
            ).pack(anchor="e", padx=12, pady=10)
            self.sheet_results = []
            self.include_vars = {}
            self.import_button.configure(state="disabled")
        except Exception as exc:
            messagebox.showerror("Header row selection failed", str(exc), parent=self)

    def analyze_workbook(self):
        if not self.result:
            messagebox.showwarning("Select workbook", "Choose an Excel workbook first.", parent=self)
            return
        if self.expected_dataset:
            selected_name = self.sheet_choice.get()
            selected_sheet = next(
                (sheet for sheet in self.result["sheets"] if sheet["sheet"] == selected_name),
                None)
            if selected_sheet is None or not selected_sheet.get("source_columns"):
                messagebox.showwarning(
                    "Select a valid worksheet",
                    "The selected worksheet has no usable header row. Choose another sheet or correct its header row.",
                    parent=self)
                return
            if self.form_profile:
                self._show_fixed_form_preview(selected_sheet)
                return
            fallback = LocalMappingAssistant._fallback_sheet_analysis(
                selected_sheet["source_columns"], dataset_type=self.expected_dataset)
            analysis = {
                "dataset_type": self.expected_dataset,
                "mappings": fallback["mappings"],
                "confidence": fallback["confidence"],
                "reason": "Dedicated import: fixed IPSGM columns; no manual mapping.",
            }
            self._show_analysis([(selected_sheet, analysis)], [])
            return
        candidates = [sheet for sheet in self.result["sheets"] if sheet.get("source_columns")]
        if not candidates:
            messagebox.showwarning("No data tables", "No worksheets with usable table headers were detected.", parent=self)
            return

        # Official college workbooks have known sheet names and fixed columns.
        # They must not be sent through AI or the generic manual-mapping screen.
        official_names = {
            "staff men", "staff women",
        }
        candidate_names = {
            " ".join(str(sheet.get("sheet") or "").casefold().replace("_", " ").split())
            for sheet in candidates
        }
        # College Details is a key/value metadata sheet, not a participant
        # table. It is read separately by _read_workbook_college_details.
        metadata_names = {"college details", "college detail", "institution details"}

        def is_official_participant_form(sheet):
            name = " ".join(str(sheet.get("sheet") or "").casefold().replace("_", " ").split())
            if name in official_names:
                return True
            title = str(sheet.get("form_title") or "").casefold()
            headers = {
                " ".join(str(column.get("header") or "").casefold().replace(".", " ").split())
                for column in sheet.get("source_columns", [])
            }
            # The revised 2026-27 form combines Games and Athletics on one
            # worksheet, usually named Sheet1 rather than Games Boys/Girls.
            # Identify it by its printed form title and participant columns,
            # not by the arbitrary worksheet name.
            return (
                "detailed entry form" in title
                and ("games" in title or "athletics" in title)
                and any("participant" in header and "name" in header for header in headers)
                and any(header in {"pin", "pin no", "pin number"} for header in headers)
            )

        participant_sheets = [sheet for sheet in candidates if is_official_participant_form(sheet)]
        if participant_sheets and candidate_names.issubset(
            official_names | metadata_names | {
                " ".join(str(sheet.get("sheet") or "").casefold().replace("_", " ").split())
                for sheet in participant_sheets
            }
        ):
            self._show_official_workbook_preview(participant_sheets)
            return

        settings = load_ai_settings()
        if not settings.get("enabled", True):
            messagebox.showwarning("AI disabled", "Enable AI-assisted mapping in AI Assistant Settings first.", parent=self)
            return
        self.analyze_button.configure(state="disabled")
        self.import_button.configure(state="disabled")
        self.status.configure(text=f"Analyzing {len(candidates)} worksheets with {settings['model']}…")

        def worker():
            analyzed = []
            errors = []
            assistant = LocalMappingAssistant(
                endpoint=settings["endpoint"], timeout=int(settings["timeout_seconds"]))
            for sheet in candidates:
                try:
                    analysis = assistant.analyze_sheet(
                        sheet["sheet"], sheet["source_columns"],
                        sheet.get("source_rows", [])[:4], settings["model"])
                except Exception as exc:
                    # AI is optional: keep the workbook usable with deterministic
                    # header detection even if the model/server is unavailable.
                    analysis = assistant._fallback_sheet_analysis(sheet["source_columns"])
                    analysis["reason"] = f"AI unavailable; automatic header matching used ({exc})"
                    errors.append(f"{sheet['sheet']}: {exc}")
                analyzed.append((sheet, analysis))
            try:
                self.after(0, lambda: self._show_analysis(analyzed, errors))
            except tk.TclError:
                pass

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _official_form_mapping(sheet, dataset_type):
        """Return deterministic mappings for the official IPSGM college templates."""
        columns = sheet.get("source_columns", [])
        normalized = {
            int(column["index"]): " ".join(
                str(column.get("header") or "").casefold().replace(".", " ").split()
            )
            for column in columns
        }
        mappings = []
        if dataset_type == "students":
            name_index = next((i for i, label in normalized.items()
                               if "name" in label and ("participant" in label or label == "name")), None)
            pin_index = next((i for i, label in normalized.items()
                              if label in {"pin", "pin no", "pin number"}), None)
            if name_index is None or pin_index is None:
                return []
            mappings = [
                {"index": name_index, "target_field": "participant_name"},
                {"index": pin_index, "target_field": "pin_number"},
            ]
        else:
            for index, label in normalized.items():
                if label in {"name", "staff name", "full name"}:
                    mappings.append({"index": index, "target_field": "full_name"})
                elif label in {"cfms id", "staff code", "employee id"}:
                    mappings.append({"index": index, "target_field": "staff_code"})
                elif label in {"college code", "institution code"}:
                    mappings.append({"index": index, "target_field": "college_code"})
                elif label in {"college name", "institution name", "polytechnic name"}:
                    mappings.append({"index": index, "target_field": "college_name"})
            required = {"full_name", "staff_code"}
            if not required.issubset({item["target_field"] for item in mappings}):
                return []
        return mappings

    def _show_official_workbook_preview(self, sheets):
        """Show a real row preview for all known sheets in an official college workbook."""
        self.sheet_results = []
        self.include_vars = {}
        for child in self.review.winfo_children():
            child.destroy()

        summary = ctk.CTkFrame(self.review, corner_radius=10)
        summary.pack(fill="x", padx=10, pady=10)
        ctk.CTkLabel(
            summary, text="Official IPSGM workbook detected",
            font=ctk.CTkFont(size=20, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(12, 3))
        details = self.workbook_default_college or {}
        college_text = (
            f"{details.get('code', '')} · {details.get('name', '')}"
            if details else "College details not detected"
        )
        ctk.CTkLabel(
            summary,
            text=f"College: {college_text}. Fixed IPSGM columns are used automatically; no mapping or AI is required.",
            wraplength=1000, justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 10))

        total_records = 0
        for sheet in sheets:
            title = " ".join(str(sheet.get("sheet") or "").casefold().replace("_", " ").split())
            form_title = str(sheet.get("form_title") or "").casefold()
            dataset_type = "staff" if title.startswith("staff ") or "staff" in form_title else "students"
            mappings = self._official_form_mapping(sheet, dataset_type)
            if not mappings:
                ctk.CTkLabel(
                    self.review, text=f"{sheet['sheet']}: required fixed columns were not detected; not selected.",
                    text_color=("#A33B3B", "#FCA5A5"),
                ).pack(anchor="w", padx=14, pady=4)
                continue
            item = {
                "sheet": sheet, "dataset_type": dataset_type, "mappings": mappings,
                "confidence": 1.0, "fixed_template": True,
                "reason": "Official IPSGM form; columns detected from the form headers.",
            }
            records = self._mapped_records(item)
            item["preview_records"] = records
            if not records:
                ctk.CTkLabel(
                    self.review, text=f"{sheet['sheet']}: no valid participant rows found.",
                    text_color=("#A33B3B", "#FCA5A5"),
                ).pack(anchor="w", padx=14, pady=4)
                continue
            self.sheet_results.append(item)
            self.include_vars[sheet["sheet"]] = tk.BooleanVar(value=True)
            total_records += len(records)

            card = ctk.CTkFrame(self.review, corner_radius=10)
            card.pack(fill="x", padx=10, pady=6)
            top = ctk.CTkFrame(card, fg_color="transparent")
            top.pack(fill="x", padx=10, pady=(8, 2))
            ctk.CTkCheckBox(
                top, text=f"{sheet['sheet']} · {len(records)} rows",
                variable=self.include_vars[sheet["sheet"]],
                command=self._refresh_import_button,
                font=ctk.CTkFont(size=14, weight="bold"),
            ).pack(side="left")
            marked = sum(
                bool(record.get("sports") or record.get("games"))
                for record in records
            )
            ctk.CTkLabel(
                top, text=f"{marked} with event selections",
                text_color=("gray35", "gray70"),
            ).pack(side="right", padx=8)

            columns = ("identifier", "name", "gender", "events")
            table_frame = ctk.CTkFrame(card, fg_color="transparent")
            table_frame.pack(fill="x", padx=10, pady=(2, 10))
            table_frame.grid_columnconfigure(0, weight=1)
            table_frame.grid_rowconfigure(0, weight=1)
            table = ttk.Treeview(
                table_frame, columns=columns, show="headings",
                height=min(9, max(4, len(records))),
            )
            labels = {
                "identifier": ("CFMS ID" if dataset_type == "staff" else "PIN", 145),
                "name": ("Name", 210), "gender": ("Gender", 85), "events": ("Selected events", 520),
            }
            for key, (label, width) in labels.items():
                table.heading(key, text=label)
                table.column(key, width=width, minwidth=70, anchor="w")
            vertical = ttk.Scrollbar(table_frame, orient="vertical", command=table.yview)
            horizontal = ttk.Scrollbar(table_frame, orient="horizontal", command=table.xview)
            table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
            table.grid(row=0, column=0, sticky="nsew")
            vertical.grid(row=0, column=1, sticky="ns")
            horizontal.grid(row=1, column=0, sticky="ew")
            for record in records:
                events = "; ".join(filter(None, (
                    str(record.get("sports") or ""), str(record.get("games") or "")
                )))
                table.insert("", "end", values=(
                    record.get("staff_code") or record.get("pin_number") or "—",
                    record.get("full_name") or record.get("participant_name") or "—",
                    record.get("gender") or "—",
                    events or ("Cricket roster" if "cricket" in title else "No event marks"),
                ))

        conflicts = self._find_workbook_identity_conflicts(self.sheet_results)
        if conflicts:
            ctk.CTkLabel(
                self.review,
                text=f"WARNING: {len(conflicts)} PIN identity conflicts found. The same PIN is assigned to different participants or genders. Import will be blocked until you uncheck conflicting sheets or correct the Excel data.",
                text_color=("#B42318", "#FCA5A5"),
                wraplength=1000, justify="left",
            ).pack(fill="x", padx=14, pady=(4, 10))
        self.status.configure(
            text=f"Preview ready: {len(self.sheet_results)} sheets, {total_records} source rows. "
                 "Repeated PINs for the same participant across event forms are merged; conflicting identities are never merged."
        )
        self.import_button.configure(state="normal" if self.sheet_results else "disabled")

    @staticmethod
    def _read_form_college_details(path, sheet_name):
        """Read the college name and code entered in the merged A5:AC5 form field."""
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            if sheet_name not in workbook.sheetnames:
                return {"name": "", "code": ""}
            raw_value = workbook[sheet_name]["A5"].value
        finally:
            workbook.close()

        value = " ".join(str(raw_value or "").split())
        if ":" in value:
            value = value.split(":", 1)[1].strip()
        if "&" not in value:
            # Legacy Games-only form stores only the college code in A5:
            # "NAME OF THE POLYTECHNIC & CODE: 010".
            return {"name": "", "code": value.strip()}
        name, code = value.rsplit("&", 1)
        return {"name": name.strip(), "code": code.strip()}

    def _show_fixed_form_preview(self, sheet):
        """Preview the official combined Games + Athletics form for one gender."""
        form_title = " ".join(str(sheet.get("form_title") or "").casefold().split())
        # Some legacy IPSGM templates have merged title cells and unusual
        # header detection. Read the printed title directly from the workbook
        # instead of relying only on the parser's inferred form_title.
        if self.path and sheet.get("sheet"):
            workbook = load_workbook(self.path, read_only=True, data_only=True)
            try:
                if sheet["sheet"] in workbook.sheetnames:
                    worksheet = workbook[sheet["sheet"]]
                    title_parts = []
                    for row in worksheet.iter_rows(min_row=1, max_row=8, max_col=29, values_only=True):
                        title_parts.extend(
                            " ".join(str(value).split())
                            for value in row
                            if isinstance(value, str) and value.strip()
                        )
                    workbook_title = " ".join(dict.fromkeys(title_parts)).casefold()
                    if workbook_title:
                        form_title = workbook_title
            finally:
                workbook.close()
        expected_gender = (
            "boys" if self.form_profile == "combined_boys"
            else "girls" if self.form_profile == "combined_girls"
            else None
        )
        if "games" not in form_title or "detailed entry form" not in form_title:
            messagebox.showerror(
                "Wrong Excel format",
                "Select an official IPSGM Games Detailed Entry Form or combined Games and Athletics Detailed Entry Form.",
                parent=self,
            )
            return
        if expected_gender and expected_gender not in form_title:
            messagebox.showerror(
                "Wrong gender form",
                f"You selected the {expected_gender.title()} import option, but this workbook is not labelled {expected_gender.upper()}.",
                parent=self,
            )
            return
        columns = sheet.get("source_columns", [])
        normalized = {
            int(column["index"]): " ".join(
                str(column.get("header") or "").casefold().replace(".", " ").split()
            )
            for column in columns
        }
        name_index = next((i for i, label in normalized.items()
                           if "name" in label and ("participant" in label or label == "name")), None)
        pin_index = next((i for i, label in normalized.items()
                          if label == "pin" or "pin number" in label), None)
        if name_index is None or pin_index is None:
            messagebox.showerror(
                "Wrong Excel form",
                "This worksheet does not contain the required NAME OF THE PARTICIPANT and PIN columns.",
                parent=self,
            )
            return
        mappings = [
            {"index": name_index, "target_field": "participant_name"},
            {"index": pin_index, "target_field": "pin_number"},
        ]
        item = {
            "sheet": sheet,
            "dataset_type": "students",
            "mappings": mappings,
            "confidence": 1.0,
            "fixed_template": True,
            "reason": "Official combined Games + Athletics form: participant name, PIN and every event column are read from the printed layout.",
        }
        records = self._mapped_records(item)
        if not records:
            messagebox.showwarning(
                "No participant rows",
                "The selected worksheet has no rows containing both participant name and PIN.",
                parent=self,
            )
            return
        self.sheet_results = [item]
        self.include_vars = {sheet["sheet"]: tk.BooleanVar(value=True)}
        for child in self.review.winfo_children():
            child.destroy()
        summary = ctk.CTkFrame(self.review)
        summary.pack(fill="x", padx=10, pady=10)
        ctk.CTkLabel(
            summary, text=f"{self.form_label} · {sheet['sheet']}",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(12, 4))
        ctk.CTkLabel(
            summary,
            text=f"Detected {len(records)} participant rows. Required columns: NAME OF THE PARTICIPANT and PIN. "
                 "Event selections are read from the form's own event columns. No mapping or AI is used.",
            wraplength=900, justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 10))

        # College Name and College Code are entered in the import window header,
        # not in this participant preview.
        preview = ctk.CTkFrame(summary, fg_color="transparent")
        preview.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        table_frame = ctk.CTkFrame(preview)
        table_frame.pack(fill="both", expand=True)
        columns = ("row", "name", "pin", "gender", "events")
        table = ttk.Treeview(
            table_frame, columns=columns, show="headings",
            height=min(14, max(5, len(records))),
        )
        headings = {
            "row": ("#", 55), "name": ("Participant name", 230),
            "pin": ("PIN", 150), "gender": ("Gender", 90),
            "events": ("Selected sports / games", 560),
        }
        for key, (label, width) in headings.items():
            table.heading(key, text=label)
            table.column(key, width=width, minwidth=55, anchor="w")
        for index, record in enumerate(records, start=1):
            events = "; ".join(filter(None, (
                str(record.get("sports") or ""), str(record.get("games") or "")
            )))
            table.insert("", "end", values=(
                index, record.get("participant_name", ""),
                record.get("pin_number", ""), record.get("gender", ""),
                events or "No event marks",
            ))
        vertical = ttk.Scrollbar(table_frame, orient="vertical", command=table.yview)
        horizontal = ttk.Scrollbar(table_frame, orient="horizontal", command=table.xview)
        table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        table.pack(side="top", fill="both", expand=True)
        vertical.pack(side="right", fill="y")
        horizontal.pack(side="bottom", fill="x")
        self.status.configure(text=f"Ready to import {len(records)} participants. Confirm after checking the preview.")
        self.import_button.configure(state="normal")

    def _show_analysis(self, analyzed, errors):
        self.sheet_results = []
        self.include_vars = {}
        for child in self.review.winfo_children():
            child.destroy()

        for sheet, analysis in analyzed:
            item = {"sheet": sheet, **analysis}
            if self.expected_dataset:
                fallback = LocalMappingAssistant._fallback_sheet_analysis(
                    sheet["source_columns"], dataset_type=self.expected_dataset)
                item["dataset_type"] = self.expected_dataset
                item["mappings"] = fallback["mappings"]
                item["confidence"] = fallback["confidence"]
                item["reason"] = "Dedicated import mode: review and confirm this worksheet's mappings."
            self.sheet_results.append(item)
            row = ctk.CTkFrame(self.review)
            row.pack(fill="x", padx=8, pady=6)
            row.grid_columnconfigure(1, weight=1)

            include = tk.BooleanVar(value=item["dataset_type"] != "unknown" and bool(item["mappings"]))
            self.include_vars[sheet["sheet"]] = include
            ctk.CTkCheckBox(
                row, text="Import", variable=include, width=80,
                command=self._refresh_import_button).grid(
                    row=0, column=0, padx=10, pady=8, sticky="nw")

            type_var = tk.StringVar(value=DATASET_LABELS.get(item["dataset_type"], "Unknown / skip"))
            dataset_options = (
                [DATASET_LABELS[self.expected_dataset], DATASET_LABELS["unknown"]]
                if self.expected_dataset else
                [DATASET_LABELS[k] for k in ("colleges", "students", "staff", "rooms", "points", "unknown")]
            )
            type_picker = ctk.CTkOptionMenu(
                row, values=dataset_options, variable=type_var, width=180)
            type_picker.grid(row=0, column=1, sticky="w", padx=6, pady=(8, 4))

            confidence_label = ctk.CTkLabel(
                row, text=f"Header match confidence: {round(float(item.get('confidence', 0)) * 100)}%",
                text_color=("gray40", "gray70"))
            confidence_label.grid(row=0, column=2, sticky="e", padx=10, pady=(8, 4))

            mapping_frame = ctk.CTkFrame(row, fg_color="transparent")
            mapping_frame.grid(row=1, column=1, columnspan=2, sticky="ew", padx=6, pady=(2, 8))
            reason_text = str(item.get("reason") or "")
            if item["dataset_type"] in {"students", "staff"}:
                reason_text += " Event columns are detected automatically; use ✓ in selected event cells."
            reason_label = ctk.CTkLabel(
                row, text=reason_text, anchor="w", justify="left",
                wraplength=850, font=ctk.CTkFont(size=10),
                text_color=("gray45", "gray65"))
            reason_label.grid(row=2, column=1, columnspan=2, sticky="ew", padx=6, pady=(0, 8))

            def render_mapping_controls(current=item, target=mapping_frame):
                for child in target.winfo_children():
                    child.destroy()
                kind = current["dataset_type"]
                fields = {
                    "colleges": ["college_code", "name", "district", "student_strength", "contact_person"],
                    "students": ["college_code", "college_name", "district", "pin_number", "participant_name", "gender", "sports", "games"],
                    "staff": ["college_code", "college_name", "district", "full_name", "staff_code", "gender", "games"],
                    "rooms": ["college_code", "college_name", "room_number", "capacity", "room_type"],
                    "points": ["college_code", "college_name", "pin_number", "event_name", "score"],
                }.get(kind, [])
                existing = {entry["index"]: entry["target_field"] for entry in current["mappings"]}
                current["_mapping_vars"] = {}
                ctk.CTkLabel(target, text="Source column", font=ctk.CTkFont(weight="bold")).grid(
                    row=0, column=0, sticky="w", padx=6, pady=3)
                ctk.CTkLabel(target, text="Destination field", font=ctk.CTkFont(weight="bold")).grid(
                    row=0, column=1, sticky="w", padx=6, pady=3)
                used = set()
                for position, column in enumerate(current["sheet"]["source_columns"][:20], start=1):
                    index = int(column["index"])
                    field = existing.get(index, "")
                    if field not in fields or field in used:
                        field = ""
                    if field:
                        used.add(field)
                    variable = tk.StringVar(value=self._field_label(field) if field else "Ignore column")
                    ctk.CTkLabel(
                        target, text=str(column.get("header") or f"Column {index + 1}"),
                        anchor="w").grid(row=position, column=0, sticky="ew", padx=6, pady=3)
                    options = ["Ignore column"] + [self._field_label(value) for value in fields]
                    picker = ctk.CTkOptionMenu(target, values=options, variable=variable, width=220)
                    picker.grid(row=position, column=1, sticky="w", padx=6, pady=3)
                    current["_mapping_vars"][index] = variable

                    def save_alias(source_header=str(column.get("header") or ""), selected=variable):
                        reverse = {self._field_label(value): value for value in fields}
                        field = reverse.get(selected.get())
                        if not field:
                            messagebox.showwarning(
                                "Choose destination field",
                                "Map this Excel column to an IPSGM field before saving its alias.",
                                parent=self)
                            return
                        alias = simpledialog.askstring(
                            "Save reusable header alias",
                            f"Save an alternative header for {self._field_label(field)}:",
                            initialvalue=source_header, parent=self)
                        if not alias:
                            return
                        try:
                            ParticipantWorkbookParser().add_custom_alias(alias, field)
                            messagebox.showinfo(
                                "Alias saved",
                                f"'{alias}' will be recognized as {self._field_label(field)} in future imports.",
                                parent=self)
                        except Exception as exc:
                            messagebox.showerror("Could not save alias", str(exc), parent=self)

                    ctk.CTkButton(
                        target, text="Save alias", width=90, height=28,
                        command=save_alias).grid(row=position, column=2, padx=5, pady=3)
                if len(current["sheet"]["source_columns"]) > 20:
                    ctk.CTkLabel(
                        target,
                        text=f"Showing the first 20 of {len(current['sheet']['source_columns'])} Excel columns. Extra columns are ignored.",
                        text_color=("gray45", "gray65"),
                    ).grid(row=21, column=0, columnspan=3, sticky="w", padx=6, pady=(6, 2))
                target.grid_columnconfigure(0, weight=1)

            def dataset_changed(value, current=item, confidence=confidence_label, reason=reason_label, target=mapping_frame, type_variable=type_var, include=include):
                reverse = {label: key for key, label in DATASET_LABELS.items()}
                kind = reverse.get(value, "unknown")
                if self.expected_dataset and kind not in {self.expected_dataset, "unknown"}:
                    kind = self.expected_dataset
                    type_variable.set(DATASET_LABELS[kind])
                current["dataset_type"] = kind
                fallback = LocalMappingAssistant._fallback_sheet_analysis(
                    current["sheet"]["source_columns"], dataset_type=kind)
                current["mappings"] = fallback["mappings"]
                current["confidence"] = fallback["confidence"] if current["mappings"] else 0.0
                confidence.configure(text=f"Header confidence: {round(float(current['confidence']) * 100)}%")
                reason_text = "Dataset type changed manually; mappings were re-evaluated from column headers."
                if kind in {"students", "staff"}:
                    reason_text += " Event columns are detected automatically; use ✓ in selected event cells."
                reason.configure(text=reason_text)
                render_mapping_controls(current, target)
                include.set(kind != "unknown" and bool(current["mappings"]))
                self._refresh_import_button()

            type_picker.configure(command=dataset_changed)
            render_mapping_controls()
            item["_row"] = row

        for sheet in self.result["sheets"]:
            if not sheet.get("source_columns"):
                ctk.CTkLabel(self.review, text=f"{sheet['sheet']} → No table detected; skipped.",
                             anchor="w").pack(fill="x", padx=12, pady=4)

        message = f"Analyzed {len(analyzed)} worksheets. Change sheet types and edit column mappings before importing."
        if errors:
            message += "\nAI issues (header-based fallback was used where possible): " + " | ".join(errors)
        self.status.configure(text=message)
        self.analyze_button.configure(state="normal")
        self.import_button.configure(
            state="normal" if any(value.get() for value in self.include_vars.values()) else "disabled")

    def _refresh_import_button(self):
        if not hasattr(self, "import_button"):
            return
        selected = any(variable.get() for variable in self.include_vars.values())
        self.import_button.configure(state="normal" if selected else "disabled")

    @staticmethod
    def _field_label(field):
        return field.replace("_", " ").title()

    @staticmethod
    def _is_selected_event_cell(value):
        if value is None:
            return False
        normalized = str(value).strip().casefold()
        # College forms use a check mark to indicate selected events.
        return normalized in {"✓", "✔", "☑", "×", "x", "yes", "y", "1", "1.0", "true", "selected"}

    def _event_column_catalogue(self, dataset_type):
        """Map normalized workbook event labels to official event names."""
        table = "events" if dataset_type == "students" else "staff_events"
        try:
            with get_connection() as connection:
                rows = connection.execute(
                    f"SELECT event_name, event_code, chest_short_code"
                    f" FROM {table} WHERE is_active=1"
                ).fetchall()
        except Exception:
            return {}

        normalize = ParticipantImportService._normalize_event_label
        catalogue = {}

        def add(label, event_names):
            key = normalize(str(label or ""))
            if not key:
                return
            values = catalogue.setdefault(key, [])
            for event_name in event_names:
                if event_name and event_name not in values:
                    values.append(event_name)

        for event in rows:
            event_name = str(event["event_name"] or "").strip()
            for value in (event_name, event["event_code"], event["chest_short_code"]):
                add(value, [event_name])

        # Reuse the participant import service's official aliases for spelling
        # variants used by college forms (e.g. Meters/Metres and 4X100 Relay).
        for alias, canonical in ParticipantImportService.EVENT_ALIASES.items():
            canonical_names = catalogue.get(normalize(canonical), [])
            if canonical_names:
                add(alias, canonical_names)
        for alias, canonical in {
            "Tripple jump": "Triple Jump",
            "Discus": "Discus",
            "4X100 Relay": "100m × 4 Relay",
            "4X400 Relay": "400m × 4 Relay",
        }.items():
            canonical_names = catalogue.get(normalize(canonical), [])
            if canonical_names:
                add(alias, canonical_names)

        # Never map a Singles/Doubles column to a generic sport event.
        # Missing official variants stay unmatched for explicit review.

        if dataset_type == "staff":
            # Older staff workbooks used one combined racket-sport column.
            # A selected combined column means both official singles/doubles events.
            for sport in ("table tennis", "badminton"):
                singles = catalogue.get(normalize(f"{sport} singles"), [])
                doubles = catalogue.get(normalize(f"{sport} doubles"), [])
                if singles and doubles:
                    add(f"{sport} (Singles & Doubles)", [*singles, *doubles])
        return catalogue

    def _mapped_records(self, item):
        index_to_field = {m["index"]: m["target_field"] for m in item["mappings"]}
        dataset_type = item.get("dataset_type")
        source_columns = item["sheet"].get("event_columns") or item["sheet"].get("source_columns", [])
        event_catalogue = self._event_column_catalogue(dataset_type) if dataset_type in {"students", "staff"} else {}
        event_indexes = {}
        for column in source_columns:
            index = int(column["index"])
            if index in index_to_field:
                continue
            header = str(column.get("header") or "").strip()
            normalized_header = ParticipantImportService._normalize_event_label(header)
            event_names = event_catalogue.get(normalized_header, [])
            # The legacy Boys Games workbook has duplicate "chess" headings
            # in columns O and P, with the actual selection mark in P. Keep
            # Chess detectable even if the local event catalogue has a naming
            # or activation mismatch; the import service resolves the official
            # gender-specific Chess event when saving the participant.
            if normalized_header == "chess" and not event_names:
                event_names = ["Chess"]
            if event_names:
                event_indexes[index] = event_names
                if normalized_header in {"tabletennissingles", "tabletennisdoubles"} and index > 0:
                    # In the supplied legacy Games form, the printed Table Tennis
                    # headings are in L/N while the tick cells are in K/M.
                    event_indexes.setdefault(index - 1, event_names)
                if normalized_header == "chess":
                    # This APT workbook prints the Chess heading in column O,
                    # but places the participant's selection tick in column P.
                    # Read both positions so the form remains compatible with
                    # templates that put the tick directly under the heading.
                    event_indexes.setdefault(index + 1, event_names)

        event_categories = {}
        if dataset_type == "students":
            try:
                with get_connection() as connection:
                    rows = connection.execute(
                        "SELECT event_name, sport_type FROM events WHERE is_active=1"
                    ).fetchall()
                for event in rows:
                    key = ParticipantImportService._normalize_event_label(event["event_name"])
                    event_categories[key] = str(event["sport_type"] or "").casefold()
            except Exception:
                event_categories = {}

        form_title = str(item["sheet"].get("form_title") or "").casefold()
        sheet_title = str(item["sheet"].get("sheet") or "").casefold()
        file_title = Path(self.path).stem.casefold() if self.path else ""
        records = []
        for row in item["sheet"].get("source_rows", []):
            record = {}
            for index, field in index_to_field.items():
                if index < len(row) and row[index] is not None:
                    record[field] = row[index]

            selected_events = []
            for index, event_names in event_indexes.items():
                if index < len(row) and self._is_selected_event_cell(row[index]):
                    selected_events.extend(event_names)

            if selected_events:
                selected_events = list(dict.fromkeys(selected_events))
                if dataset_type == "students":
                    sports, games = [], []
                    for event_name in selected_events:
                        category = event_categories.get(
                            ParticipantImportService._normalize_event_label(event_name), ""
                        )
                        (sports if category == "athletics" else games).append(event_name)
                    if sports:
                        record["sports"] = "; ".join(dict.fromkeys(sports))
                    if games:
                        record["games"] = "; ".join(dict.fromkeys(games))
                elif dataset_type == "staff":
                    record["games"] = "; ".join(selected_events)

            # Dedicated gender workflows define the selected gender. Reject rows
            # explicitly labelled for the opposite group instead of importing them.
            if dataset_type == "staff" and self.gender_profile:
                selected_gender = str(self.gender_profile).strip().casefold()
                raw_gender = str(record.get("gender") or "").strip().casefold()
                expected = "male" if selected_gender in {"male", "men"} else "female"
                if raw_gender:
                    normalized_raw = {"m": "male", "men": "male", "male": "male", "f": "female", "women": "female", "female": "female"}.get(raw_gender, raw_gender)
                    if normalized_raw != expected:
                        raise ValueError(f"Worksheet '{item['sheet']['sheet']}' contains a {raw_gender} row in the {expected.title()} import.")
                record["gender"] = "Male" if expected == "male" else "Female"

            # Separate Boys/Girls college forms often omit a Gender column.
            if dataset_type in {"students", "staff"} and not record.get("gender"):
                source_title = " ".join((sheet_title, form_title, file_title, self.form_profile or "", self.gender_profile or ""))
                # Check female labels first: "women" contains the substring "men".
                if any(token in source_title for token in ("girls", "girl", "women", "female")):
                    record["gender"] = "Female"
                elif any(token in source_title for token in ("boys", "boy", "men", "male")):
                    record["gender"] = "Male"

            # Multi-row college forms contain a subheader row (Singles/Doubles)
            # before the participant list. Never pass those rows to the importer.
            if dataset_type == "students":
                if not record.get("participant_name") or not record.get("pin_number"):
                    continue
            elif dataset_type == "staff":
                if not record.get("full_name") or not record.get("staff_code"):
                    continue
            elif not record:
                continue

            records.append(record)
        return records

    def _find_workbook_identity_conflicts(self, items):
        """Find one PIN reused for different people across selected form sheets."""
        seen = {}
        conflicts = []
        for item in items:
            records = item.get("preview_records") or self._mapped_records(item)
            for record in records:
                pin = "".join(str(record.get("pin_number") or "").split()).upper()
                if not pin:
                    continue
                name = " ".join(str(record.get("participant_name") or "").split())
                gender = str(record.get("gender") or "").strip()
                identity = (name.casefold(), gender.casefold())
                previous = seen.get(pin)
                if previous and previous["identity"] != identity:
                    conflicts.append({
                        "pin": pin, "first_name": previous["name"],
                        "first_gender": previous["gender"], "first_sheet": previous["sheet"],
                        "next_name": name, "next_gender": gender,
                        "next_sheet": item["sheet"]["sheet"],
                    })
                elif not previous:
                    seen[pin] = {
                        "identity": identity, "name": name, "gender": gender,
                        "sheet": item["sheet"]["sheet"],
                    }
        return conflicts

    def import_selected(self):
        selected = [
            item for item in self.sheet_results
            if self.include_vars.get(item["sheet"]["sheet"]) and self.include_vars[item["sheet"]["sheet"]].get()
        ]
        if not selected:
            messagebox.showwarning("Nothing selected", "Select at least one recognized worksheet.", parent=self)
            return
        conflicts = self._find_workbook_identity_conflicts(selected)
        if conflicts:
            examples = "\n".join(
                f"{row['pin']}: {row['first_name']} ({row['first_gender'] or 'gender unknown'}) "
                f"in {row['first_sheet']} conflicts with {row['next_name']} "
                f"({row['next_gender'] or 'gender unknown'}) in {row['next_sheet']}"
                for row in conflicts[:8]
            )
            messagebox.showerror(
                "Conflicting participant PINs",
                f"{len(conflicts)} PIN identity conflicts were found across the selected sheets. "
                "The same PIN is assigned to different names or genders. These rows cannot be safely imported. "
                "Correct the PINs in Excel, or uncheck the conflicting sheet(s), then preview again.\n\n"
                f"Examples:\n{examples}",
                parent=self,
            )
            return
        selected.sort(key=lambda item: IMPORT_ORDER.get(item["dataset_type"], 99))
        self.workbook_college_codes = []
        if self.workbook_default_college:
            self.workbook_college_codes.append(self.workbook_default_college["code"])
        for item in selected:
            if item["dataset_type"] == "colleges":
                self.workbook_college_codes.extend(
                    str(record.get("college_code") or "").strip()
                    for record in self._mapped_records(item)
                    if record.get("college_code")
                )
        self.workbook_college_codes = list(dict.fromkeys(self.workbook_college_codes))
        if not messagebox.askyesno(
            "Confirm all-in-one import",
            f"Import {len(selected)} selected worksheets from {Path(self.path).name}?\n"
            "Colleges are processed first, then students, staff, rooms and points. "
            "Each worksheet is validated before its records are saved. If a later sheet fails, earlier completed sheets may already be imported.",
            parent=self,
        ):
            return
        outcomes = []
        try:
            for item in selected:
                kind = item["dataset_type"]
                if kind == "unknown":
                    continue
                if not self.form_profile and not item.get("fixed_template"):
                    mapping_vars = item.get("_mapping_vars", {})
                    allowed_fields = {
                        "colleges": ["college_code", "name", "district", "student_strength", "contact_person"],
                        "students": ["college_code", "college_name", "district", "pin_number", "participant_name", "gender", "sports", "games"],
                        "staff": ["college_code", "college_name", "district", "full_name", "staff_code", "gender", "games"],
                        "rooms": ["college_code", "college_name", "room_number", "capacity", "room_type"],
                        "points": ["college_code", "college_name", "pin_number", "event_name", "score"],
                    }.get(kind, [])
                    reverse_fields = {self._field_label(field): field for field in allowed_fields}
                    item["mappings"] = [
                        {"index": index, "target_field": reverse_fields[variable.get()]}
                        for index, variable in mapping_vars.items()
                        if variable.get() in reverse_fields
                    ]
                records = self._mapped_records(item)
                mapped_fields = set(item_field for record in records for item_field in record)
                required = set(REQUIRED_FIELDS.get(kind, set()))
                # Student, staff and points rows must identify their owning
                # college. Room rows are different: _import_rooms always uses
                # Andhra Polytechnic, Kakinada as the host college.
                if kind in {"students", "staff", "points"}:
                    required.discard("college_code")
                    entered_college_details = (
                        self.expected_dataset in {"students", "staff"}
                        and self.import_college_name_entry.get().strip()
                        and self.import_college_code_entry.get().strip()
                    )
                    if not entered_college_details and not ({"college_code", "college_name"} & mapped_fields) and not self._selected_default_college_code() and len(getattr(self, "workbook_college_codes", [])) != 1:
                        raise ValueError(
                            f"Worksheet '{item['sheet']['sheet']}' needs a College Name or College Code column, or select the workbook's college above.")
                missing = required - mapped_fields
                if not records or missing:
                    raise ValueError(
                        f"Worksheet '{item['sheet']['sheet']}' is missing required mapped fields: "
                        + ", ".join(sorted(missing))
                    )
                if kind == "colleges":
                    result = self.handlers._import_colleges(records)
                elif kind == "students":
                    result = self._import_students(item, records)
                elif kind == "staff":
                    records = self._apply_default_college(records, create_missing=True)
                    result = self.handlers._import_staff(
                        records,
                        competition_level=self.competition_level_var.get(),
                    )
                elif kind == "rooms":
                    # Host college is resolved inside _import_rooms; no
                    # college columns are required in the room workbook.
                    result = self.handlers._import_rooms(records)
                elif kind == "points":
                    records = self._apply_default_college(records)
                    result = self.handlers._import_points(records)
                else:
                    continue
                outcomes.append((item["sheet"]["sheet"], kind, result))
        except Exception as exc:
            summary = "\n".join(
                f"{name} ({kind}): {result}" for name, kind, result in outcomes)
            messagebox.showerror(
                "Import stopped",
                f"{exc}\n\nCompleted sheets before this error:\n{summary or 'None'}",
                parent=self)
            return
        summary_lines = []
        for name, kind, result in outcomes:
            if kind == "students":
                summary_lines.append(
                    f"{name} [students]: {result.get('inserted', 0)} new participants, "
                    f"{result.get('updated_existing', 0)} existing participants updated with event choices, "
                    f"{result.get('identity_conflicts', 0)} PIN/name/gender conflicts (not merged), "
                    f"{result.get('duplicate_in_sheet', 0)} duplicate rows in this sheet, "
                    f"{result.get('invalid', 0)} invalid rows"
                )
                pending_events = [
                    detail for detail in result.get("event_preference_details", [])
                    if detail.get("status") == "PENDING"
                ]
                if pending_events:
                    summary_lines.extend(
                        f"  PENDING EVENT · {detail.get('source_event_name')} · "
                        f"{detail.get('participant_name')} ({detail.get('pin_number')}): {detail.get('reason')}"
                        for detail in pending_events[:30]
                    )
            else:
                summary_lines.append(
                    f"{name} [{kind}]: imported {result.get('imported', result.get('inserted', 0))}, "
                    f"skipped {result.get('skipped', result.get('duplicates', 0))}"
                )
        summary = "\n".join(summary_lines)
        messagebox.showinfo("All-in-one import completed", summary or "No records were imported.", parent=self)
        self.import_button.configure(state="disabled")

    def _college_for_reference(self, connection, code=None, name=None, create_if_missing=False, district=None):
        # Student/staff workbooks may be the first place a college appears.
        # Create it from the explicitly mapped code + name instead of requiring
        # a separate Colleges worksheet to have been imported first.
        return self.handlers._college_reference(
            code, name, connection, create_if_missing=create_if_missing, district=district)

    def _selected_default_college_code(self):
        """Return the explicitly selected source college, if one was chosen."""
        variable = getattr(self, "default_college_var", None)
        choices = getattr(self, "college_choice_map", {})
        if variable is None:
            return None
        return choices.get(variable.get())

    def _apply_default_college(self, records, create_missing=False):
        default_code = self._selected_default_college_code()
        if not default_code and len(getattr(self, "workbook_college_codes", [])) == 1:
            default_code = self.workbook_college_codes[0]
        details = self.workbook_default_college or {}
        if self.expected_dataset == "staff":
            college_name = self.import_college_name_entry.get().strip()
            college_code = self.import_college_code_entry.get().strip()
            if not college_name or not college_code:
                raise ValueError("College Name and College Code are required before importing staff.")
            details = {"name": college_name, "code": college_code}
            default_code = college_code
        with get_connection() as connection:
            for row_number, record in enumerate(records, start=2):
                code = record.get("college_code") or default_code
                name = record.get("college_name")
                if not name and details and str(code or "").strip() == details["code"]:
                    name = details["name"]
                college = self._college_for_reference(
                    connection, code, name,
                    create_if_missing=create_missing or bool(details), district=record.get("district") or details.get("district"))
                if college is None:
                    if not default_code:
                        raise ValueError(
                            f"Row {row_number}: Excel has no College Name or College Code. "
                            "Add College Name or College Code to the Excel sheet.")
                    college = self._college_for_reference(connection, code=default_code, district=record.get('district'))
                record["college_code"] = college["college_code"]
                record["college_name"] = college["name"]
        return records

    def _import_students(self, item, records):
        default_code = self._selected_default_college_code()
        if not default_code and len(getattr(self, "workbook_college_codes", [])) == 1:
            default_code = self.workbook_college_codes[0]
        details = self.workbook_default_college or {}
        if self.expected_dataset == "students":
            college_name = self.import_college_name_entry.get().strip()
            college_code = self.import_college_code_entry.get().strip()
            if not college_name or not college_code:
                raise ValueError("Enter both College Name and College Code in the import window before importing students.")
            # Keep the code as text so values such as 010 retain their leading zero.
            details = {"name": college_name, "code": college_code}
            default_code = college_code
        validator = ParticipantDataValidator()
        prepared = []
        with get_connection() as connection:
            for row_number, record in enumerate(records, start=2):
                row = dict(record)
                row_code = row.get("college_code") or default_code or details.get("code")
                row_name = row.get("college_name")
                if not row_name and details and str(row_code or "").strip() == str(details.get("code") or "").strip():
                    row_name = details.get("name")
                college = self._college_for_reference(
                    connection, row_code, row_name,
                    create_if_missing=True, district=row.get("district") or details.get("district"))
                if college is None:
                    raise ValueError(
                        f"Student worksheet '{item['sheet']['sheet']}', row {row_number}: "
                        "College Name or College Code is missing in Excel and the workbook has no College Details sheet.")
                row["college_code"] = college["college_code"]
                row["college_name"] = college["name"]
                prepared.append(row)
        validation = validator.validate(prepared)
        grouped = {}
        invalid_by_college = {}
        with get_connection() as connection:
            for checked in validation["records"]:
                record = checked["record"]
                code = str(record.get("college_code") or "").strip()
                college = self._college_for_reference(
                    connection, code, record.get("college_name"),
                    create_if_missing=True, district=record.get("district"))
                if college is None:
                    raise ValueError(
                        f"Student worksheet '{item['sheet']['sheet']}' contains a row without a resolvable college.")
                college_id = int(college["id"])
                if checked["errors"]:
                    invalid_by_college[college_id] = invalid_by_college.get(college_id, 0) + 1
                else:
                    grouped.setdefault(college_id, []).append(record)
            importer = ParticipantImportService(connection)
            results = []
            for college_id, group in grouped.items():
                results.append(importer.import_records(
                    college_id=college_id, source_file=Path(self.path).name,
                    source_sheet=item["sheet"]["sheet"], records=group,
                    invalid_count=invalid_by_college.get(college_id, 0)))
        duplicate_rows = [
            duplicate for result in results for duplicate in result.get("duplicates", [])
        ]
        return {
            "inserted": sum(result["inserted"] for result in results),
            "duplicates": len(duplicate_rows),
            "updated_existing": sum(
                1 for duplicate in duplicate_rows
                if duplicate.get("reason") == "already_registered"
            ),
            "identity_conflicts": sum(
                1 for duplicate in duplicate_rows
                if duplicate.get("reason") == "identity_conflict"
            ),
            "duplicate_in_sheet": sum(
                1 for duplicate in duplicate_rows
                if duplicate.get("reason") == "duplicate_in_workbook"
            ),
            "invalid": validation["summary"]["invalid"],
            "event_preferences": {
                "matched": sum(result.get("event_preferences", {}).get("matched", 0) for result in results),
                "unmatched": sum(result.get("event_preferences", {}).get("unmatched", 0) for result in results),
            },
            "event_preference_details": [
                detail for result in results
                for detail in result.get("event_preference_details", [])
            ],
        }
