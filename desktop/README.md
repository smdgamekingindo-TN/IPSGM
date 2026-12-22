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

The Fees & Contributions workspace can record actual college payments separately from calculated dues. Each payment receives a unique receipt number and stores the charge, competition level where applicable, date, payment method, optional transaction reference and notes.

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
- Competition levels: Regional and State
- College create, list, search, update and permanent deletion of a selected college with linked operational records
- College code uniqueness and required-field/email validation
- CustomTkinter college management screen
- Adaptive participant workbook parser: scans worksheets for likely header rows, suggests canonical field mappings using aliases/fuzzy matching, and retains source rows for manual mapping
- Editable column mapping screen with per-worksheet field selectors
- Participant data validation for required names/PINs, duplicate PINs, gender normalization, DOB parsing and row-level review/errors
- Transactional workbook import into SQLite, with college-scoped duplicate skipping and import batch audit history
- Optional local LLM mapping assistant through a llama.cpp-compatible local HTTP server
- Participant data validator: normalizes names, PINs, gender and dates; reports missing required fields, duplicate PINs and review warnings without silently guessing

## Current development status
Participant workbook imports are now connected to SQLite. The operator selects the owning college and worksheet, reviews mappings and validation, then explicitly confirms importing valid rows. Existing PINs for that college are skipped; invalid rows are excluded; warnings remain visible for operator review. Each import records a batch ID, source file/sheet, inserted/duplicate/invalid counts and timestamp. Accepted rows and the batch audit record are committed together; a database error rolls the transaction back.

The main screen is an operations dashboard with college, participant, event-entry and result-award totals; navigation is grouped by the actual operator workflow. All management screens use a shared workspace header: opening a workspace hides the dashboard, and Back or the window close button destroys the workspace and restores the dashboard. The Excel mapping/import dialog follows the same hide-and-return behavior. The official event catalogue is read-only so unofficial events cannot be added accidentally. The college screen is connected to SQLite. Separate Participant Management, Event Management and Participant Assignment windows are connected to the local services. The operator manages the participant records imported from college workbooks, inspects eligibility, maintains the event catalogue, and assigns selected participants to events at Regional or State level. There is no student self-registration or student application workflow. Imported students and staff have operator-controlled approval/rejection actions.

The import dialog currently imports one selected worksheet per batch. To process another worksheet in the same workbook, run the import again and select that worksheet. A dedicated import-history screen lists batches by college, source file, worksheet, status and aggregate inserted/duplicate/invalid counts. Student records can be selected, edited without changing their college/PIN identity, approved, marked not approved, or permanently deleted together with their dependent records. Staff records have the same approval/rejection and selected-deletion controls. The audit schema stores aggregate row outcomes only; it does not retain a per-source-row error/duplicate detail ledger. The official 2026–27 event catalogue is seeded from the IPSGM guidelines: boys/girls athletics, gender-specific games, event short codes, and page-8 institution participation limits. Participant assignments enforce individual athletics limits and configured institution event capacities, and generate chest numbers in the `college_code-event_short_name-sequence` format. College-submitted event choices are preserved during import, matched to the official catalogue when unambiguous, and flagged for review when unmatched. The old registration table is retained as `legacy_event_registrations` for data preservation; it is no longer used by the application.

## Optional local AI mapping assistant

The import workflow works without AI. The AI button only proposes column mappings; an operator must review them before validation. No workbook is uploaded to a cloud service. The assistant sends column headings and up to five sample rows to the local model server on the same computer.

The app expects a llama.cpp-compatible server at `http://127.0.0.1:9931/v1/chat/completions`.

Recommended model choices:

- **Light:** `ggml-org/Qwen3.5-0.8B-GGUF` — use on modest college PCs; lower quality but small.
- **Balanced:** `Qwen2.5-3B-Instruct` in a Q4 GGUF quantization — better mapping reasoning; prefer a machine with 8 GB or more RAM.

Install a current llama.cpp build separately, then start the server with the selected GGUF model. Example for the light model:

```bash
llama-server -hf ggml-org/Qwen3.5-0.8B-GGUF -c 4096 --host 127.0.0.1 --port 9931
```

For the balanced model, use its Q4 GGUF file with `-m /path/to/model.gguf` instead. Keep the server bound to `127.0.0.1`; the assistant does not need a network service or cloud API.

Model download is a one-time setup per computer/model. The first download needs internet; subsequent use can be offline. Actual speed depends on CPU, available RAM and storage. The 0.8B model is the default recommendation for lower-spec systems; the 3B option is not guaranteed to run smoothly on every 8 GB PC.

## Participant eligibility rules

The eligibility service currently evaluates the rules that can be represented without inventing missing official policy:

- Under 21 on the supplied guideline reference date, **2026-06-01**.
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

Student and event management windows are now connected to these services. Student editing, approval/rejection, permanent selected-record deletion and the import-history overview are implemented. Eligibility uses the admission year encoded in the student PIN. Student registration requires neither birth date, phone number nor year/branch. New staff register as participating faculty. Editing an existing record preserves its original role and stored contact details. Participant-to-event assignment management, official event catalogue seeding, event-choice import, institution limits and chest-number generation are implemented. Faculty/staff records, approval/rejection, permanent selected-record deletion and staff-game assignments are available. The fee calculator applies ₹400 Regional / ₹600 State once per assigned student per level, ₹500 per participating-faculty event per level, and the institution contribution of ₹50 per enrolled student with a ₹750 minimum. It separates the host-paid ₹500/day officiating umpire/referee honorarium from college dues. Host rooms can be created and allocated by bed capacity to participating colleges. The guidelines provide free, unfurnished accommodation on request; room occupancy is tracked for logistics and does not add a fee. The dashboard has a prominent **ADD POINTS** action and a matching navigation item. The Add Points screen lets the operator choose the competition level and event, select one or more assigned participants, choose their placing, and save. Points are calculated automatically from the official sports/games table rather than typed as arbitrary values. Event results are stored individually against each assigned student and event. A team or relay placing is entered for each selected roster member, so each participant receives their own award. College standings sum those individual student-event awards; they do not award a single lump sum per college. Separate standings are available for overall, boys/girls sports, individual sports, and boys/girls games. Staff workbook import, room/result exports, and further reports remain to be implemented.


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

Press F1 on the dashboard to open **Getting started**. Follow the task links or choose **Add first college** to register a college manually. **Import data** offers blank Excel templates for colleges, students, staff and rooms. Start with colleges, keep codes consistent, and review the column choices and preview before confirming. Room imports can allocate accommodation automatically.

Use **Staff → Staff event rules** to choose individual or team events and set player and substitute limits. Choose **Fee calculator** for individual collections and reversals. Select a row under **Payments** to export a receipt PDF.


### Portable Linux build

Download the IPSGM-linux artifact, extract the single file and run
`chmod +x IPSGM && ./IPSGM` from its directory. GitHub ZIP downloads may lose
the executable permission. Python, Qt and the database migrations are bundled.
The Linux binary uses Qt only. The legacy launcher remains available from source.

The build targets x86-64 Linux with glibc 2.35 or newer and a graphical desktop.
It uses the system display and graphics drivers and needs a writable temporary
directory where programs can run. The SQLite database stays in the user data
directory when the executable is replaced.
