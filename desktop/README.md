# IPSGM Desktop

Offline, single-user desktop application for managing the Inter Polytechnic Sports and Games Meet.


## Database backup and restore

The desktop application stores its SQLite database in the operating system's per-user application data directory. Use **Database Backup / Restore** from the sidebar to create a standalone `.sqlite3` backup or restore a previously created backup.

- Backups are produced with SQLite's online backup API, so committed data in WAL mode is included consistently.
- The application verifies SQLite integrity, required IPSGM tables, applied migrations, and foreign-key consistency before accepting a backup.
- Restoring a backup first creates and verifies a timestamped `*.before-restore-*.sqlite3` safety copy beside the active database.
- Restore only backups created from a compatible IPSGM Desktop database. Close other IPSGM instances before restoring.
- Keep backup files somewhere separate from the computer running IPSGM (for example, an external drive) to protect against device failure.

## Fee payment ledger

The Fees & Contributions workspace can record actual college payments separately from calculated dues. Each payment receives a unique receipt number and stores the charge, competition level where applicable, date and notes. Qt records new payments as cash automatically.

- Supports partial payments against student Regional/State fees, participating-faculty event fees and the one-time institution contribution.
- Rejects a payment that exceeds the currently calculated outstanding balance for that charge.
- Shows due, paid and outstanding amounts plus recent receipts for the selected college and competition level.
- Institution contribution is level-independent and is recorded once, not once per level.
- Payment records are append-only in the desktop UI; corrections/refunds require an explicit future adjustment workflow rather than deleting history.

The official guidelines specify the fee amounts, not a receipt format or payment collection workflow. This ledger is an administrative feature built on top of those amounts; it does not claim to be an official government receipt.

## Stack
- Python 3.11+
- PySide6 (Qt 6), with CustomTkinter available in legacy mode
- openpyxl for `.xlsx` and `.xlsm` workbook reading
- SQLite via Python's built-in sqlite3 module
- No remote database or database server

## Setup
```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
python -m pip install -r requirements.txt
python main.py
```

Run these commands from the `desktop/` directory.

## Qt Quick dashboard preview

Run `python qt_main.py --qml` from `desktop/` to try the animated dashboard.
The preview uses your normal SQLite database and settings. Edits persist.
Use `IPSGM_DATA_DIR` to point to a separate directory for testing.
Launch without `--qml` to return to the Widgets dashboard.

Students and Staff use Qt Quick tables with sliding registration forms. Click
a row to edit, Ctrl-click to toggle individual rows, or Shift-click a range.
The form button hides the editor without clearing a draft. Double-click a
student to check eligibility. Returning to Dashboard preserves the form.
Changing levels asks before closing workspaces, including hidden drafts.
Other workspaces use the existing Qt Widgets screens. Select a college to edit
it or double-click to open its roster. Ctrl+F searches the directory, Ctrl+N
adds a college, F5 refreshes and F1 opens the guide. On narrow screens,
hover over a college for its coordinator and phone. Settings controls the
theme, meet level and animations.

## Tests
```bash
python -m unittest discover -s tests -v
```

## Local data
The database is created automatically:
- Linux: `~/.local/share/ipsgm-desktop/ipsgm.sqlite3`
- Windows: `%LOCALAPPDATA%\\IPSGM Desktop\\ipsgm.sqlite3`

Set `IPSGM_DATA_DIR` to use another data directory. Local database files are excluded from Git.

## Implemented
- SQLite connection and migrations
- **Settings → IPSGM level** sets Regional (default) or State across Qt windows. Save edits before switching. Confirming the change closes other windows. Registrations, imported preferences and chest numbers are shared. Payments, room allocations, official assignments and results use the selected level.
- College create, list, search, update and permanent deletion of a selected college with linked operational records
- College code uniqueness and required-field/email validation
- Qt 6 registration workspaces with direct Excel import and export
- College-scoped PIN checks and import history in SQLite

## Excel entry forms

Choose **Students → Student template** for the current registration sheet. Enter one row per event. Repeat the college, PIN and student name on every row, for example `010 - Andhra Polytechnic`, `24010-EC-061` and `Arun Kumar`. Select **Import Students**. Qt student entries use boys’ eligibility rules. Mobile, date of birth, branch / department and year of study are optional and editable in Student Management. Review the first 50 rows and the distinct student and college counts before importing.

- The required headings are **College Name and Code**, **Event Name**, **Student PIN** and **Student Full Name**. Use **Date of Birth**, **Branch / Department**, **Year of Study** and **Mobile Number** for additional details. The importer ignores **Remarks**. Enter dates as Excel dates, DD/MM/YYYY or YYYY-MM-DD.
- Multiple events for one college and PIN merge into one student. Selecting that student shows the imported details. Reimport fills missing details without overwriting existing values. Unmatched events remain available for review.
- The existing registration list export and older event tick sheets remain available. Use **Settings → Enable interface animations** to turn dashboard motion on or off.

Open **Students**, **Staff** or **Room allocation**. Choose Import, select one or more Excel files and confirm the row count. Each matching sheet is read automatically. Export saves the visible list. Export an empty list to get a template. These lists are for registration, so importing them does not restore approvals or payments. Use database backup for a full transfer.

- **Students** accepts athletics, games and combined entry forms. The polytechnic line gives the college code. Use a tick under each event. Matching names and PINs can gain new events from another file. Conflicting identities are skipped.
- **Staff** accepts the same tick layout with staff events, or an exported staff list. Use Staff Code or CFMS ID when available. Games use the active IPSGM level.
- **Rooms** reads Room Number and Room Limit. Room Type is optional and defaults to mixed. Use the allocation controls after adding rooms.

## Participant eligibility rules

The eligibility service currently evaluates the rules that can be represented without inventing missing official policy:

- The guidelines require participants to be under 21 on **2026-06-01**. Check age manually. The software stores DOB when supplied and checks the admission year from the PIN.
- Bona fide regular student status, or industrial training that is part of the academic schedule.
- Athletics event limits: boys/Male: maximum 3 track and 2 field; girls/Female: maximum 2 track and 2 field.
- Existing and proposed athletics entries are counted together for the selected competition level.

The service returns `ELIGIBLE`, `INELIGIBLE`, or `NEEDS_REVIEW`, with passed checks, errors, unresolved checks, reference date and rule version. Joining-year eligibility is derived from the first two digits of the PIN, regardless of hyphens or branch-code layout. For an IPSGM year of 2026, joining cohorts 2024, 2025 and 2026 are within the allowed three-year window; 2023 and earlier are outside it. The window is calculated from `EligibilityRules.current_ipsm_year`, so it moves automatically when the configured meet year changes.

**Intentionally not auto-decided:** Regional-to-State qualification, event-specific limits not yet fully transcribed, and unclassified athletics events. Missing DOB or unconfirmed student status produces review rather than a guessed decision. Verify the original official guidelines and confirm interpretations before production use.

Eligibility checks are available from the Participant Management window and are persisted with their rule version and decision details. The unresolved official rules remain review-only.

## Student and event database foundation

Migration `0002_students_events_eligibility.sql` adds:

- Student records linked to colleges, with college-scoped unique PINs.
- An event catalogue with sport type, athletics track/field classification and gender category.
- The original migration created a legacy student event-registration table. Migration 0004 preserves it as `legacy_event_registrations` and creates operator-managed `event_assignments` with chest-number storage.
- Append-only eligibility check history with rule version, reference date and JSON decision details.

`StudentService` maintains imported participant records and persists eligibility decisions. `ParticipantAssignmentService` checks event category compatibility, evaluates event limits using existing plus proposed assignments, blocks assignments that are definitely ineligible, and generates chest numbers. Outcomes marked `NEEDS_REVIEW` remain visible for operator review rather than being silently treated as ineligible.

Student and event management windows are now connected to these services. Student editing, approval/rejection, permanent selected-record deletion and the import-history overview are implemented. Eligibility uses the admission year encoded in the student PIN. Student registration requires neither birth date, phone number nor year/branch. New staff register as participating faculty. Editing an existing record preserves its original role and stored contact details. Participant-to-event assignment management, official event catalogue seeding, event-choice import, institution limits and chest-number generation are implemented. Faculty/staff records, approval/rejection, permanent selected-record deletion and staff-game assignments are available. The fee calculator applies ₹400 Regional / ₹600 State once per assigned student per level, ₹500 per participating-faculty event per level, and the institution contribution of ₹50 per enrolled student with a ₹750 minimum. It separates the host-paid ₹500/day officiating umpire/referee honorarium from college dues. Host rooms can be created and allocated by bed capacity to participating colleges. The guidelines provide free, unfurnished accommodation on request; room occupancy is tracked for logistics and does not add a fee. The dashboard has a prominent **ADD POINTS** action and a matching navigation item. The Add Points screen lets the operator choose an event, select one or more assigned participants, choose their placing, and save. Points are calculated automatically from the official sports/games table rather than typed as arbitrary values. Event results are stored individually against each assigned student and event. A team or relay placing is entered for each selected roster member, so each participant receives their own award. College standings sum those individual student-event awards; they do not award a single lump sum per college. Separate standings are available for overall, boys/girls sports, individual sports, and boys/girls games.


## Windows executable packaging

Build the single-file Windows GUI executable from a Windows machine or Windows CI runner. From this `desktop/` directory:

```powershell
python -m pip install -r requirements.txt
python -m pip install pyinstaller
python -m unittest discover -s tests -v
pyinstaller --clean --noconfirm IPSGM.spec
```

The PyInstaller spec bundles CustomTkinter resources and the SQL migration directory. The application fails with a clear startup error if migration files are missing instead of silently creating an incomplete database. A Linux-built executable is not a substitute for a Windows build. The Windows executable still requires a real Windows GUI smoke test before release.

## Qt desktop

Run `python main.py` or open the packaged executable. Search with Ctrl+F, add a college with Ctrl+N and refresh from SQLite with F5. Select a column heading to sort. Double-click a college for participants. Filters affect the directory only. Settings controls the theme and displayed season. Changing the season does not change eligibility rules.

For the earlier gender-specific import forms or legacy workflows, run `python main.py --legacy` or start the packaged Windows executable with `--legacy`. Both interfaces share the same local database. Close one before opening the other.

### First meet

Press F1 on the dashboard to open **Getting started**. Follow the task links or choose **Add first college** to register a college manually. Use the Excel buttons inside Students, Staff and Room allocation.

Use **Staff → Staff event rules** to choose individual or team events and set player and substitute limits. Choose **Fee calculator** for individual collections and reversals. Choose **Generate receipts** in the fee calculator, or answer **Yes** after recording payments. The receipt window preselects the new payments.

The acknowledgement header uses the [Andhra Polytechnic, Kakinada crest](https://andhrapolytechnickakinada.ac.in//media/andhrapolytechnickakinada_ac_in/1672074065.jpg) bundled for offline printing. The meet year follows the dashboard setting.

The receipt type defaults to **Students only**. Select one college or **All colleges** for the current IPSGM level. A4 acknowledgements use the configured academic year and summarize the current roster without listing names or PINs.

- **Combined** includes students and participating staff on the same page. **Students only** and **Staff only** restrict the counts and totals to that category.
- **Separate** creates one acknowledgement for each category with a valid payment. The optional institution contribution appears once per college on the first page in the export.
- **Save one PDF** combines the pages in one file. **Save separate PDFs** creates a new folder containing one file per acknowledgement.
- **Individual receipts** opens the transaction list for reprinting selected 80 mm slips.

Student totals include approved active students with an active assignment at the selected level or a matched event preference. Use **No event** in the calculator to review excluded students. Only fully settled participants count as paid. Partial payments reduce the balance. A dash indicates that a count does not apply or a historical payment cannot be attributed to individual participants. Reversals remove payments from new exports and retain the database audit record. Previously saved PDFs remain unchanged.

In Student Management, click a PIN, edit it in the form and choose **Update Student**. Use **Dashboard** to switch back while keeping the workspace open. Reopening the same workspace brings it forward with the form intact.


### Portable Linux build

Download the IPSGM-linux artifact, extract the single file and run
`chmod +x IPSGM && ./IPSGM` from its directory. GitHub ZIP downloads may lose
the executable permission. Python, Qt and the database migrations are bundled.
The Linux binary uses Qt only. The legacy launcher remains available from source.

The build targets x86-64 Linux with glibc 2.35 or newer and a graphical desktop.
It uses the system display and graphics drivers and needs a writable temporary
directory where programs can run. The SQLite database stays in the user data
directory when the executable is replaced.
