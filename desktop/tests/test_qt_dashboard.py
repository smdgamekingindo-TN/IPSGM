import os
from pathlib import Path
import subprocess
import sys
import unittest

from ipsgm.ui.directory import CollegeRow, visible_rows


class DirectoryTests(unittest.TestCase):
    def test_filter_and_sort_without_modifying_snapshot(self):
        rows = [
            CollegeRow(1, "ABC", "Alpha", 10, 1, "B-9", "Ali", "East"),
            CollegeRow(2, "XYZ", "Beta", 0, 2, "", "Joe", "West"),
        ]
        for term in ("abc", " ALPhA ", "b-9", "ALI", "East"):
            self.assertEqual(visible_rows(rows, term, "All colleges", "name", True), rows[:1])
        for group in ("No rooms", "No students"):
            self.assertEqual(visible_rows(rows, "", group, "name", False), rows[1:])
        self.assertEqual(visible_rows(rows, "", "All colleges", "total", False), rows[::-1])
        self.assertEqual(rows[0].id, 1)

    def test_desktop_workspaces(self):
        subprocess.run(
            [sys.executable, "qt_workspace_smoke.py"],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            check=True, timeout=90,
        )

    def test_quick_dashboard(self):
        subprocess.run(
            [sys.executable, "qt_quick_smoke.py"],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"},
            check=True, timeout=60,
        )
