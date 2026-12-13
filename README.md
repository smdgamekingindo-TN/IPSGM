# IPSGM

Offline-first management application for the Inter Polytechnic Sports and Games Meet.

## Platforms

- **Windows:** PySide6 desktop application; CI packages a standalone `IPSGM.exe`.
- **Linux:** PySide6 desktop application; CI packages a standalone `IPSGM` executable.
- **Android:** touch-first Kivy application; CI builds an installable APK.

The desktop uses SQLite in the operating system's application-data directory. The application does not require a remote database server. The Android app shares the Python domain logic and SQLite schema where supported.

## Desktop

```bash
cd desktop
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
python -m pip install -r requirements.txt
python main.py
```

The production desktop launcher is PySide6. The previous CustomTkinter launcher is retained in `desktop/legacy_main.py` for rollback/reference.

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

GitHub Actions workflows:

- `.github/workflows/desktop-windows.yml` — Windows tests, PyInstaller build and startup smoke test.
- `.github/workflows/desktop-linux.yml` — Linux tests and PyInstaller build.
- `.github/workflows/qt-migration.yml` — dedicated PySide6 workspace import, unit tests, Windows/Linux packaging and packaged-startup smoke tests.
- `.github/workflows/android.yml` — Android APK build.

The desktop artifacts are standalone executables; the Android artifact is an installable APK. Successful workflow runs retain artifacts for 14 days.

## Mobile feature status

The Android foundation includes the responsive dashboard, searchable college and participant lists, event catalogue, and participant-level Add Points flow. Excel import, participant editing, event assignment, staff, fees and accommodation still require dedicated mobile workflows; the desktop app remains the complete operator console.

## Project structure

- `desktop/ipsgm/services` — shared business rules and workflows
- `desktop/ipsgm/database` and `desktop/migrations` — SQLite persistence and immutable migrations
- `desktop/ipsgm/ui` — PySide6 desktop interface and retained legacy UI
- `desktop/qt_main.py` — PySide6 application entry point
- `mobile` — Android presentation layer
- `.github/workflows` — Windows, Linux, Qt migration and Android CI
