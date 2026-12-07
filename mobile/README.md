# IPSGM Android

Touch-first Android operator client. It uses the existing SQLite database and reuses the desktop application's business-rule services.

## Build

```bash
cd mobile
buildozer android debug
```

The first build downloads the Android SDK/NDK and Python-for-Android toolchain. Later builds reuse Buildozer's cache.

## Mobile workflows

- Dashboard overview and local offline database
- College creation, editing, deactivation and searchable college directory
- Participant creation, editing, deactivation and searchable participant directory
- Official event catalogue
- Assign participants to events with Regional/State eligibility and quota checks
- Enter individual student placings and calculate points using the official scoring service
- College standings with level, sport and gender filters
- College fee summaries using the official fee calculation service
- Create rooms, allocate beds to participating colleges and update occupancy
- Add college staff records and assign participating faculty to staff events

## Current limitations

The Android client is a mobile-first operator companion, not yet a complete replacement for the desktop operator console. Excel workbook import/mapping, full import-history workflows, and data export/backup remain desktop-only. The official event catalogue is read-only on mobile.

## Data

The database is stored in Android's app-private data directory. Uninstalling the app may remove its local database; export/backup support should be added before relying on it as the only copy of competition data.
