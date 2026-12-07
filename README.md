# IPSGM

Offline-first management application for the Inter Polytechnic Sports and Games Meet.

## Platforms

- **Windows:** responsive CustomTkinter desktop interface; CI packages a single-file `IPSGM.exe`.
- **Linux:** responsive CustomTkinter desktop interface; CI packages a single-file `IPSGM` executable.
- **Android:** touch-first Kivy interface; CI builds an installable APK.

All platforms use the same Python domain logic and SQLite schema where supported. The database is stored in each platform's app-specific writable data directory. No Python installation or database server is required by the packaged artifacts.

## Desktop

```bash
cd desktop
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
python -m pip install -r requirements.txt
python main.py
```

Run tests from `desktop/`:

```bash
python -m unittest discover -s tests -v
```

## Android

See [mobile/README.md](mobile/README.md). Build locally with Buildozer:

```bash
cd mobile
buildozer android debug
```

The first Android build downloads the SDK/NDK and Python-for-Android toolchain.

## CI artifacts

The GitHub Actions workflow at `.github/workflows/build.yml` runs desktop tests and creates:
- `IPSGM-windows` — standalone Windows executable
- `IPSGM-linux` — standalone Linux executable
- `IPSGM-android-debug` — Android APK

Artifacts are attached to successful workflow runs for 14 days. The workflow runs on pushes to `main` and `feature/**`, pull requests targeting `main`, tags beginning with `v`, and manual dispatch.

## Mobile feature status

The Android foundation includes the responsive dashboard, searchable college and participant lists, event catalogue, and participant-level Add Points flow. It shares the desktop database and scoring service. Excel import, participant editing, event assignment, staff, fees, and accommodation screens still require dedicated mobile workflows; the desktop app remains the complete operator console during this implementation phase.

## Project structure

- `desktop/ipsgm/services` — shared business rules and workflows
- `desktop/ipsgm/database` and `desktop/migrations` — SQLite persistence and immutable migrations
- `desktop/ipsgm/ui` — Windows/Linux desktop interface
- `mobile` — Android presentation layer
- `.github/workflows/build.yml` — multi-platform build and test pipeline
