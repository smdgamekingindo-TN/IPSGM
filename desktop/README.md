# IPSGM Desktop

Offline-first desktop application for managing the Inter Polytechnic Sports and Games Meet. The production Windows/Linux interface is built with **PySide6** and uses the existing Python services and SQLite database.

## Desktop workspaces

- College dashboard, college details and participant roster.
- Student and staff management, approval/rejection and selected-record deletion.
- Excel Import Centre with worksheet selection, editable column mapping, validation and import preview.
- Imported Event Choices review, to link college-supplied event names to the official event catalogue.
- Random unique chest-number allocation for approved and paid athletics participants; chest numbers are stored as whole numbers without a prefix.
- Money Calculator and Fee Collection & Receipts, including partial payments, over-collection protection, receipt history and CSV export.
- Room inventory, mixed/separate room allocation, per-college allocation overview and Excel export.
- Points Entry for student/staff events, team member selection, live Winnings and Excel export.
- Database backup/restore with validation and a safety backup before restore.
- Clear All Data with two explicit confirmation steps; the official event catalogue and fee rules are preserved.

All workspaces call the established services. The Qt UI does not create a parallel schema or reimplement fee, eligibility, import, allocation or scoring rules.

## Stack

- Python 3.11+
- PySide6
- SQLite via Python's built-in `sqlite3`
- openpyxl for `.xlsx` and `.xlsm` workbook support
- CustomTkinter remains in dependencies only for the retained rollback launcher

## Setup

Run these commands from the `desktop/` directory:

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
python -m pip install -r requirements.txt
python main.py
```

`main.py` is the production PySide6 launcher. The previous CustomTkinter launcher is retained as `legacy_main.py` for rollback/reference and is not used by the production package.

## Tests

```bash
python -m unittest discover -s tests -v
```

The Qt-specific workflow also compiles the Qt sources, imports the migrated workspaces, builds the PyInstaller executable and smoke-tests packaged startup on Windows and Linux.

## Windows and Linux packaging

Build on the target operating system from the `desktop/` directory:

```bash
python -m pip install -r requirements.txt
python -m pip install pyinstaller
python -m unittest discover -s tests -v
pyinstaller --clean --noconfirm IPSGM.spec
```

The PyInstaller spec packages `qt_main.py`, PySide6 runtime files and the SQL migration directory. Windows and Linux executables must be built on their respective operating systems; a Linux build is not a Windows executable.

GitHub Actions artifacts are published by:

- `.github/workflows/qt-migration.yml` — dedicated PySide6 build and startup smoke test.
- `.github/workflows/desktop-windows.yml` — Windows compile, tests, package and startup smoke test.
- `.github/workflows/desktop-linux.yml` — Linux compile, tests and package.

## Local data and database safety

The SQLite database is stored in the operating system's per-user application data directory:

- Linux: `~/.local/share/ipsgm-desktop/ipsgm.sqlite3`
- Windows: `%LOCALAPPDATA%\\IPSGM Desktop\\ipsgm.sqlite3`

Set `IPSGM_DATA_DIR` to use another data directory. Local database files are excluded from Git.

Use **Database Backup & Restore** before major data operations. Backups are created with SQLite's online backup API and checked for integrity, required tables, migrations and foreign-key consistency. Restore first creates a verified safety copy of the current database.

## Fee ledger

The payment ledger records actual collections separately from calculated dues. It supports partial payments against student Regional/State fees, participating-faculty event fees and the one-time institution contribution. The existing `PaymentService` validates amounts and rejects over-collection. Each accepted payment receives a unique receipt number and stores its charge, level where applicable, date, payment method, optional reference and notes. Receipt history can be exported to CSV.

The ledger is an administrative collection feature; it does not claim to be an official government receipt. Payment records are append-only through the desktop UI.

## Eligibility and event data

Eligibility, event limits, scoring, import validation, room allocation and payment calculations remain governed by the existing services and SQL migrations. For an IPSGM year of 2026, the configured three-year joining-cohort window includes 2024, 2025 and 2026; 2023 and earlier are outside that window. The eligibility service also evaluates age using its configured guideline reference date and returns review states when required information is missing. Confirm interpretations against the official meet guidelines before operational use.

The official event catalogue and fee rules are retained during Clear All Data. Operational participant, assignment, result, room and payment records are cleared only after the operator confirms twice.
