"""PySide6 points-entry workspace for student and staff event results."""
from __future__ import annotations

from functools import partial
from typing import Any

from PySide6.QtCore import QSignalBlocker
from ipsgm.ui.qt_refresh import refresh_button
from ipsgm.app_settings import meet_level
from ipsgm.ui.qt_responsive import add_workspace_table, WrapRow, fit_dialog
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog, QGridLayout, QSizePolicy,
    QAbstractItemView, QDialog, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QHeaderView,
)

from ipsgm.ui.qt_dropdown import Dropdown
from ipsgm.database.connection import get_connection
from ipsgm.services.championship import Championship, FORMS
from ipsgm.services.college_service import CollegeService
from ipsgm.services.event_service import EventService
from ipsgm.services.staff_service import StaffService
from ipsgm.services.event_points_service import EventPointsService


def results_button(window):
    button = QPushButton("Export Excel")
    button.setObjectName("primaryButton")

    def show_exports():
        dialog = window.findChild(ResultsExportDialog)
        if dialog is None:
            dialog = ResultsExportDialog(window)
            fit_dialog(dialog)
        dialog.showNormal()
        dialog.raise_()
        dialog.activateWindow()

    button.clicked.connect(show_exports)
    return button


class ResultsExportDialog(QDialog):
    """Choose one workbook at a time and keep the picker open for further exports."""

    def __init__(self, parent):
        super().__init__(parent)
        self.level = parent.level.currentText()
        self.setWindowTitle("Export Excel · IPSGM")
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel("Export Excel")
        title.setObjectName("pageTitle")
        top.addWidget(title)
        top.addStretch()
        scope = QLabel(f"{self.level}  ·  All colleges")
        scope.setObjectName("muted")
        top.addWidget(scope)
        root.addLayout(top)

        def section(text):
            root.addSpacing(6)
            heading = QLabel(text)
            heading.setObjectName("sectionTitle")
            root.addWidget(heading)

        def choice(label, form, title, **options):
            button = QPushButton(label)
            button.setAccessibleName(title)
            button.setProperty("report", form)
            button.setObjectName("primaryButton")
            button.setCursor(Qt.PointingHandCursor)
            button.setAutoDefault(False)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.clicked.connect(partial(self.export, form, title, **options))
            return button

        section("Participant points")
        grid = QGridLayout()
        grid.setSpacing(8)
        for row, form in enumerate(("Sports", "Games")):
            grid.addWidget(QLabel(form), row, 0)
            for col, label in enumerate(("Ranked", "Unranked"), 1):
                grid.addWidget(choice(label, form, f"{form} - {label}", ranked=col == 1), row, col)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        grid.setColumnMinimumWidth(0, 88)
        root.addLayout(grid)
        hint = QLabel("Ranked by total points  ·  Unranked in college order")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        section("College-wise points")
        root.addWidget(choice("All games and sports", "Final", "College-wise points"))
        section("Winners and runners-up")
        winners = QHBoxLayout()
        for category in ("Sports", "Games", "Staff Games"):
            winners.addWidget(choice(category, "Winners", f"{category} Winners and Runners-up",
                                     category=category), 1)
        root.addLayout(winners)
        root.addStretch()
        close = QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.close)
        root.addWidget(close, alignment=Qt.AlignRight)
        self.resize(510, 440)

    def export(self, form, title, _checked=False, *, ranked=False, category=None):
        from ipsgm.services.winners_export import export_winners
        from ipsgm.ui.qt_batch import run_batch

        level = self.level
        filename = FORMS["Final"] if form == "Final" else f"IPSGM {level} {title}.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self, f"{title} · All colleges · {level}", filename, "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"

        def write():
            with get_connection() as connection:
                if form == "Winners":
                    export_winners(connection, level, path, category=category)
                    return
                report = Championship(connection, level)
            report.export(form, path, ranked=ranked)

        try:
            run_batch(self, "Export results", f"Writing {title}…", write)
        except Exception as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        QMessageBox.information(self, "Results exported", path)


class QtPointsEntryDialog(QDialog):
    """Enter official placements for individual, college-team and staff events."""

    PARTICIPANT_HEADERS = ("Chest No.", "PIN / CFMS ID", "Participant / Team", "College", "Position", "Points")
    RESULT_HEADERS = ("Position", "Participant / Team", "College", "Event", "Points")

    def refresh_data(self):
        self.refresh_all()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Points Entry · IPSGM")
        self.resize(1500, 940)
        self.setMinimumSize(1050, 700)
        self.colleges = CollegeService().list_colleges()
        self.college_ids = {"All Colleges": None}
        self.college_ids.update({
            f'{row["college_code"]} · {row["name"]}': int(row["id"])
            for row in self.colleges
        })
        with get_connection() as connection:
            self.student_events = [dict(row) for row in EventService(connection).list_events()
                                   if row["gender_category"] != "Female"]
            self.staff_events = [dict(row) for row in StaffService(connection).list_staff_events()]
        self._build()
        self.on_category_changed()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        heading = WrapRow()
        title = QLabel("Points Entry")
        title.setObjectName("pageTitle")
        heading.addWidget(title)
        heading.addStretch(1)
        championship = QPushButton("Championship")
        championship.clicked.connect(self.show_championship)
        heading.addWidget(championship)
        heading.addWidget(results_button(self))
        root.addLayout(heading)
        root.addWidget(QLabel(
            "Select an event, choose the participant or college team, then record the official finishing position. "
            "Points are calculated by the existing IPSGM scoring rules."
        ))

        filters = WrapRow()
        self.level = Dropdown()
        self.level.addItem(meet_level())
        self.level.setEnabled(False)
        self.category = Dropdown()
        self.category.addItems(["Sports", "Games"])
        self.college = Dropdown()
        self.college.addItems(list(self.college_ids))
        self.participant_type = Dropdown()
        self.participant_type.addItems(["Students", "Staff"])
        self.event_combo = Dropdown()
        self.mode = Dropdown()
        self.mode.addItems(["Individual", "Team"])
        for label, widget in (
            ("Level", self.level), ("Category", self.category),
            ("College", self.college), ("Participant", self.participant_type),
            ("Event", self.event_combo), ("Scoring mode", self.mode),
        ):
            column = QVBoxLayout()
            column.addWidget(QLabel(label))
            column.addWidget(widget)
            filters.addLayout(column, 2 if widget in (self.college, self.event_combo) else 1)
        filters.addWidget(refresh_button(self))
        root.addLayout(filters)
        self.level.currentIndexChanged.connect(self.refresh_all)
        self.category.currentIndexChanged.connect(self.on_category_changed)
        self.college.currentIndexChanged.connect(self.refresh_all)
        self.participant_type.currentIndexChanged.connect(self.on_participant_type_changed)
        self.event_combo.currentIndexChanged.connect(self.refresh_all)
        self.mode.currentIndexChanged.connect(self.refresh_all)

        root.addWidget(QLabel("Eligible event participants"))
        self.participant_count = QLabel("Loading participants…")
        self.participant_count.setObjectName("muted")
        root.addWidget(self.participant_count)
        self.participant_table = QTableWidget(0, len(self.PARTICIPANT_HEADERS))
        self.participant_table.setHorizontalHeaderLabels(self.PARTICIPANT_HEADERS)
        self._configure_table(self.participant_table)
        self.participant_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        add_workspace_table(self, root, self.participant_table, 3)

        actions = WrapRow()
        self.position = Dropdown()
        self.position.addItems(["1st", "2nd", "3rd", "Tie"])
        actions.addWidget(QLabel("Finishing position"))
        actions.addWidget(self.position)
        actions.addWidget(QLabel("Sports: 5 / 3 / 2; tie: 1. Games: 10 / 5 / 3; tie: 0."))
        actions.addStretch(1)
        winnings = QPushButton("Winnings & Export")
        winnings.clicked.connect(self.open_winnings)
        actions.addWidget(winnings)
        members = QPushButton("View Team Members")
        members.clicked.connect(self.view_team_members)
        actions.addWidget(members)
        save = QPushButton("Save Position & Points")
        save.setObjectName("primaryButton")
        save.clicked.connect(self.save_positions)
        actions.addWidget(save)
        root.addLayout(actions)

        root.addWidget(QLabel("Recorded results"))
        self.results_count = QLabel("0 recorded results")
        self.results_count.setObjectName("muted")
        root.addWidget(self.results_count)
        self.results_table = QTableWidget(0, len(self.RESULT_HEADERS))
        self.results_table.setHorizontalHeaderLabels(self.RESULT_HEADERS)
        self._configure_table(self.results_table)
        self.results_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        add_workspace_table(self, root, self.results_table, 2)

    @staticmethod
    def _configure_table(table: QTableWidget) -> None:
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setStretchLastSection(True)

    def _event_options(self) -> list[dict[str, Any]]:
        if self.participant_type.currentText() == "Staff":
            return self.staff_events
        wanted = "athletics" if self.category.currentText() == "Sports" else "games"
        return [row for row in self.student_events if str(row.get("sport_type", "")).casefold() == wanted]

    def on_category_changed(self, *_args) -> None:
        is_sports = self.category.currentText() == "Sports"
        with QSignalBlocker(self.participant_type), QSignalBlocker(self.mode):
            self.participant_type.clear()
            self.participant_type.addItems(["Students"] if is_sports else ["Students", "Staff"])
            self.mode.setEnabled(not is_sports)
            if is_sports:
                self.mode.setCurrentText("Individual")
        self.on_participant_type_changed()

    def on_participant_type_changed(self, *_args) -> None:
        is_staff = self.participant_type.currentText() == "Staff"
        if is_staff:
            with QSignalBlocker(self.mode):
                self.mode.setCurrentText("Individual")
            self.mode.setEnabled(False)
        elif self.category.currentText() == "Games":
            self.mode.setEnabled(True)
        options = self._event_options()
        self.event_combo.blockSignals(True)
        self.event_combo.clear()
        for row in options:
            label = f'{row.get("event_name", "Event")} · {row.get("gender_category", "")}'
            if not is_staff:
                label = row["event_name"]
            self.event_combo.addItem(label, (int(row["id"]), "STAFF" if is_staff else "STUDENT"))
        self.event_combo.blockSignals(False)
        self.refresh_all()

    def _selected_event(self):
        data = self.event_combo.currentData()
        if not data:
            return None
        event_id, kind = data
        return kind, int(event_id)

    @staticmethod
    def _position_label(row: dict[str, Any]) -> str:
        if row.get("tied"):
            return "4th (Tie)" if int(row.get("place") or 0) == 4 else "Tie"
        return {1: "1st", 2: "2nd", 3: "3rd", 4: "4th"}.get(row.get("place"), "—")

    def refresh_all(self, *_args) -> None:
        self.refresh_participants()
        self.refresh_results()

    def refresh_participants(self) -> None:
        selected = self._selected_event()
        self.participant_table.setRowCount(0)
        self.team_assignment_map: dict[str, list[int]] = {}
        self.team_members_map: dict[str, list[dict[str, Any]]] = {}
        if selected is None:
            self.participant_count.setText("No matching events available.")
            return
        kind, event_id = selected
        college_id = self.college_ids.get(self.college.currentText())
        team_mode = kind == "STUDENT" and self.category.currentText() == "Games" and self.mode.currentText() == "Team"
        show_chest = kind == "STUDENT" and self.category.currentText() == "Sports"
        try:
            with get_connection() as connection:
                level_row = connection.execute(
                    "SELECT id FROM competition_levels WHERE code=?",
                    (self.level.currentText().upper(),),
                ).fetchone()
                if level_row is None:
                    raise ValueError("Selected competition level is not configured.")
                level_id = int(level_row["id"])
                if kind == "STUDENT":
                    EventPointsService(connection).sync_approved_event_preferences(
                        competition_level=self.level.currentText()
                    )
                    rows = [dict(row) for row in connection.execute(
                        """SELECT a.id, COALESCE(cn.chest_number, s.chest_number) AS chest_number,
                                  s.pin_number, s.participant_name, c.id AS college_id,
                                  c.college_code, c.name AS college_name, rr.points, rr.place, rr.tied
                           FROM event_assignments a
                           JOIN students s ON s.id=a.student_id
                           JOIN colleges c ON c.id=s.college_id
                           LEFT JOIN event_chest_numbers cn ON cn.assignment_id=a.id
                           LEFT JOIN event_result_entries rr ON rr.assignment_id=a.id
                           WHERE a.event_id=? AND a.competition_level_id=?
                             AND (? IS NULL OR s.college_id=?)
                             AND a.is_active=1 AND s.is_active=1
                             AND EXISTS (
                                 SELECT 1 FROM payment_records pr
                                 JOIN fee_rules fr ON fr.charge_code=pr.charge_code
                                 WHERE pr.college_id=s.college_id AND pr.is_voided=0
                                   AND pr.level_code=?
                                   AND pr.charge_code='STUDENT_'||?
                                   AND pr.notes=('PERSON_PAYMENT|STUDENT|'||s.id||'|'||?)
                                 GROUP BY pr.college_id, pr.charge_code, pr.notes, fr.amount_paise
                                 HAVING SUM(pr.amount_paise)>=fr.amount_paise
                             )
                           ORDER BY c.college_code, s.participant_name COLLATE NOCASE""",
                        (event_id, level_id, college_id, college_id,
                         self.level.currentText().upper(), self.level.currentText().upper(),
                         self.level.currentText().upper()),
                    ).fetchall()]
                else:
                    rows = [dict(row) for row in connection.execute(
                        """SELECT a.id, s.staff_code AS pin_number,
                                  s.full_name AS participant_name, c.id AS college_id,
                                  c.college_code, c.name AS college_name, rr.points, rr.place, rr.tied
                           FROM staff_event_assignments a
                           JOIN staff_members s ON s.id=a.staff_id
                           JOIN colleges c ON c.id=s.college_id
                           LEFT JOIN staff_event_result_entries rr ON rr.assignment_id=a.id
                           WHERE a.staff_event_id=? AND a.competition_level_id=?
                             AND (? IS NULL OR s.college_id=?)
                             AND s.is_active=1
                           ORDER BY c.college_code, s.full_name COLLATE NOCASE""",
                        (event_id, level_id, college_id, college_id),
                    ).fetchall()]
            if team_mode:
                grouped: dict[int, list[dict[str, Any]]] = {}
                for record in rows:
                    grouped.setdefault(int(record["college_id"]), []).append(record)
                for college_key, members in grouped.items():
                    first = members[0]
                    places = {self._position_label(member) for member in members}
                    scores = {member["points"] for member in members}
                    position = next(iter(places)) if len(places) == 1 else "Mixed" if places else "—"
                    points = next(iter(scores)) if len(scores) == 1 else max(
                        (int(score) for score in scores if score is not None), default=None
                    )
                    iid = f"TEAM_{college_key}"
                    self.team_assignment_map[iid] = [int(member["id"]) for member in members]
                    self.team_members_map[iid] = members
                    values = ("—", "—", f'TEAM · {len(members)} players',
                              f'{first["college_code"]} · {first["college_name"]}',
                              position, points if points is not None else "—")
                    self._append_participant(values, iid)
            else:
                for record in rows:
                    values = (
                        record.get("chest_number") or "—" if show_chest else "—",
                        record.get("pin_number") or "—", record["participant_name"],
                        f'{record["college_code"]} · {record["college_name"]}',
                        self._position_label(record),
                        record["points"] if record["points"] is not None else "—",
                    )
                    self._append_participant(values, str(record["id"]))
            self.participant_count.setText(
                f'{len(grouped) if team_mode else len(rows)} '
                f'{"college team(s)" if team_mode else "participant(s)"} loaded · {self.level.currentText()}'
            )
            if not rows:
                self.participant_count.setText("No approved event assignments found for this event and level.")
        except Exception as exc:
            self.participant_count.setText("Could not load participants.")
            QMessageBox.critical(self, "Participant list failed", str(exc))

    def _append_participant(self, values: tuple[Any, ...], identity: str) -> None:
        row = self.participant_table.rowCount()
        self.participant_table.insertRow(row)
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            if column in (0, 4, 5):
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if column == 0:
                item.setData(Qt.ItemDataRole.UserRole, identity)
            self.participant_table.setItem(row, column, item)

    def save_positions(self) -> None:
        selected_rows = self.participant_table.selectionModel().selectedRows()
        if not selected_rows:
            QMessageBox.warning(
                self, "Select participants",
                "Select one participant for an individual event, or select the college team for a team event.",
            )
            return
        event = self._selected_event()
        if event is None:
            return
        kind, _event_id = event
        ids: list[int] = []
        for index in selected_rows:
            identity = str(self.participant_table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole))
            ids.extend(self.team_assignment_map.get(identity, [int(identity)] if identity.isdigit() else []))
        if not ids:
            QMessageBox.warning(self, "No assignments", "No active participant assignments were selected.")
            return
        choice = self.position.currentText()
        tied = choice == "Tie"
        is_games = kind == "STAFF" or self.category.currentText() == "Games"
        place = (1 if is_games else 4) if tied else {"1st": 1, "2nd": 2, "3rd": 3}[choice]
        answer = QMessageBox.question(
            self, "Confirm result",
            f"Save {choice} for {len(ids)} assignment(s)? Points will be calculated automatically.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            with get_connection() as connection:
                service = EventPointsService(connection)
                if kind == "STAFF":
                    service.record_staff_placement(
                        assignment_ids=ids, place=min(place, 3), tied=tied
                    )
                else:
                    service.record_placements(assignment_ids=ids, place=place, tied=tied)
            QMessageBox.information(
                self, "Results saved",
                f"Saved {choice} for {len(ids)} participant assignment(s).",
            )
            self.refresh_all()
        except Exception as exc:
            QMessageBox.critical(self, "Position not saved", str(exc))

    def show_championship(self):
        level = self.level.currentText()
        try:
            with get_connection() as connection:
                leaders = Championship(connection, level).leaders()
        except Exception as exc:
            QMessageBox.warning(self, "Championship", str(exc))
            return
        box = QMessageBox(self)
        box.setWindowTitle("Championship")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"Boys · {level} · All colleges")
        box.setInformativeText("\n\n".join(f"{key}\n{value}" for key, value in leaders.items())
                               + "\n\nOverall requires points in both sports and games.")
        box.exec()

    def open_winnings(self) -> None:
        dialog = QtWinningsDialog(self)
        dialog.setModal(False)
        fit_dialog(dialog)
        dialog.show()
        self._winnings_dialog = dialog

    def view_team_members(self) -> None:
        selected = self.participant_table.selectionModel().selectedRows()
        if selected:
            identity = str(self.participant_table.item(selected[0].row(), 0).data(Qt.ItemDataRole.UserRole))
            members = self.team_members_map.get(identity)
        else:
            members = None
        if not members:
            QMessageBox.information(self, "Select a team", "Select a TEAM row to view its members.")
            return
        lines = "\n".join(
            f'{member.get("pin_number") or "—"} · {member.get("participant_name") or "—"}'
            for member in members
        )
        QMessageBox.information(self, "Team Members", lines)

    def refresh_results(self, silent: bool = False) -> None:
        selected = self._selected_event()
        self.results_table.setRowCount(0)
        if selected is None:
            self.results_count.setText("0 recorded results")
            return
        kind, event_id = selected
        college_id = self.college_ids.get(self.college.currentText())
        try:
            with get_connection() as connection:
                service = EventPointsService(connection)
                rows = (
                    service.list_staff_event_results(
                        competition_level=self.level.currentText(), event_id=event_id,
                        college_id=college_id,
                    ) if kind == "STAFF" else service.list_event_results(
                        competition_level=self.level.currentText(), event_id=event_id,
                        college_id=college_id,
                    )
                )
            team_view = kind == "STUDENT" and self.category.currentText() == "Games" and self.mode.currentText() == "Team"
            if team_view:
                grouped: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
                for record in rows:
                    key = (record["college_id"], record["place"], record["tied"], record["points"])
                    grouped.setdefault(key, []).append(record)
                display = []
                for members in grouped.values():
                    first = members[0]
                    display.append((
                        self._position_label(first), f'TEAM · {len(members)} players',
                        f'{first["college_code"]} · {first["college_name"]}',
                        first["event_name"], max(int(member["points"] or 0) for member in members),
                    ))
            else:
                display = [
                    (self._position_label(record), record["participant_name"],
                     f'{record["college_code"]} · {record["college_name"]}',
                     record["event_name"], record["points"])
                    for record in rows
                ]
            for values in display:
                row = self.results_table.rowCount()
                self.results_table.insertRow(row)
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value if value is not None else "—"))
                    if column in (0, 4):
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.results_table.setItem(row, column, item)
            self.results_count.setText(
                f'{len(display)} {"team result(s)" if team_view else "recorded result(s)"}'
            )
        except Exception as exc:
            self.results_count.setText("Could not refresh results.")
            if not silent:
                QMessageBox.critical(self, "Results refresh failed", str(exc))



class QtWinningsDialog(QDialog):
    """Live winnings report for student and staff events, with Excel export."""

    HEADERS = ("Position", "Participant / Team Members", "College", "Event", "Points")

    def refresh_data(self):
        self.refresh_results()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Winnings · Live Results")
        self.resize(1350, 820)
        self.setMinimumSize(950, 620)
        colleges = CollegeService().list_colleges()
        self.college_ids = {"All Colleges": None}
        self.college_ids.update({
            f'{row["college_code"]} · {row["name"]}': int(row["id"])
            for row in colleges
        })
        with get_connection() as connection:
            self.student_events = [dict(row) for row in EventService(connection).list_events()
                                   if row["gender_category"] != "Female"]
            self.staff_events = [dict(row) for row in StaffService(connection).list_staff_events()]
        self.event_options: dict[str, tuple[str, int] | None] = {"All Events": None}
        for row in self.student_events:
            self.event_options[row["event_name"]] = ("STUDENT", int(row["id"]))
        for row in self.staff_events:
            self.event_options[f'STAFF · {row["event_name"]} · {row["gender_category"]}'] = ("STAFF", int(row["id"]))
        self._build()
        self.refresh_results()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        title = QLabel("Winnings · Live Results")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        filters = WrapRow()
        self.level = Dropdown()
        self.level.addItem(meet_level())
        self.level.setEnabled(False)
        self.college = Dropdown()
        self.college.addItems(list(self.college_ids))
        self.event_combo = Dropdown()
        self.event_combo.addItems(list(self.event_options))
        for label, widget in (("Competition level", self.level), ("College", self.college), ("Event", self.event_combo)):
            column = QVBoxLayout()
            column.addWidget(QLabel(label))
            column.addWidget(widget)
            filters.addLayout(column, 2 if widget is self.event_combo or widget is self.college else 1)
        filters.addWidget(results_button(self))
        filters.addWidget(refresh_button(self))
        root.addLayout(filters)
        self.count = QLabel("0 recorded results")
        self.count.setObjectName("muted")
        root.addWidget(self.count)
        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        QtPointsEntryDialog._configure_table(self.table)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        add_workspace_table(self, root, self.table, 1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        root.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        self.level.currentIndexChanged.connect(self.refresh_results)
        self.college.currentIndexChanged.connect(self.refresh_results)
        self.event_combo.currentIndexChanged.connect(self.refresh_results)

    @staticmethod
    def _position(row: dict[str, Any]) -> str:
        if row.get("tied"):
            return "4th (Tie)" if int(row.get("place") or 0) == 4 else "Tie"
        return {1: "1st", 2: "2nd", 3: "3rd", 4: "4th"}.get(row.get("place"), "—")

    def _load_rows(self) -> list[dict[str, Any]]:
        college_id = self.college_ids.get(self.college.currentText())
        selected = self.event_options.get(self.event_combo.currentText())
        with get_connection() as connection:
            service = EventPointsService(connection)
            if selected is None:
                student_rows = service.list_event_results(
                    competition_level=self.level.currentText(), college_id=college_id
                )
                staff_rows = service.list_staff_event_results(
                    competition_level=self.level.currentText(), college_id=college_id
                )
            elif selected[0] == "STAFF":
                student_rows = []
                staff_rows = service.list_staff_event_results(
                    competition_level=self.level.currentText(), event_id=selected[1],
                    college_id=college_id,
                )
            else:
                staff_rows = []
                student_rows = service.list_event_results(
                    competition_level=self.level.currentText(), event_id=selected[1],
                    college_id=college_id,
                )
            limits = {
                ("STUDENT", int(row["event_id"])): int(row["max_on_field"])
                for row in connection.execute(
                    "SELECT event_id, max_on_field FROM event_participation_limits"
                ).fetchall()
            }
            limits.update({
                ("STAFF", int(row["staff_event_id"])): int(row["max_on_field"])
                for row in connection.execute(
                    "SELECT staff_event_id, max_on_field FROM staff_event_participation_limits"
                ).fetchall()
            })
        combined = [("STUDENT", row) for row in student_rows] + [("STAFF", row) for row in staff_rows]
        grouped: dict[tuple[Any, ...], list[tuple[str, dict[str, Any]]]] = {}
        output: list[dict[str, Any]] = []
        for kind, row in combined:
            if limits.get((kind, int(row["event_id"])), 1) > 2:
                key = (kind, int(row["college_id"]), row.get("place"), row.get("tied"),
                       int(row["event_id"]), row.get("points"))
                grouped.setdefault(key, []).append((kind, row))
            else:
                item = dict(row)
                item["participant_name"] = row.get("participant_name") or ""
                item["pin_number"] = row.get("pin_number") or ""
                item["kind"] = kind
                output.append(item)
        for members in grouped.values():
            first = dict(members[0][1])
            first["participant_name"] = ", ".join(sorted(
                {str(row.get("participant_name") or "") for _, row in members if row.get("participant_name")},
                key=str.casefold,
            ))
            first["pin_number"] = ", ".join(
                str(row.get("pin_number")) for _, row in members if row.get("pin_number")
            )
            first["kind"] = members[0][0]
            output.append(first)
        output.sort(key=lambda row: (
            str(row.get("event_name") or "").casefold(),
            -int(row.get("points") or 0),
            str(row.get("college_code") or ""),
            str(row.get("participant_name") or "").casefold(),
        ))
        return output

    def refresh_results(self, *_args, silent: bool = False) -> None:
        try:
            self.rows = self._load_rows()
            self.table.setRowCount(0)
            for record in self.rows:
                row_index = self.table.rowCount()
                self.table.insertRow(row_index)
                values = (
                    self._position(record), record.get("participant_name") or "—",
                    f'{record.get("college_code", "")} · {record.get("college_name", "")}',
                    record.get("event_name") or "—", record.get("points", "—"),
                )
                for column, value in enumerate(values):
                    self.table.setItem(row_index, column, QTableWidgetItem(str(value)))
            self.count.setText(f"{len(self.rows)} recorded result(s)")
        except Exception as exc:
            self.count.setText("Could not refresh winnings.")
            if not silent:
                QMessageBox.critical(self, "Winnings refresh failed", str(exc))
