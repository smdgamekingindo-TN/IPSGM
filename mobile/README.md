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
- Create, list, restore, export and import validated SQLite backups through Android's document picker, with a safety backup before restore
- Configurable AI server address with connection checks for OpenAI-compatible and Ollama APIs
- Select `.xlsx` / `.xlsm` workbooks, inspect sheets, confirm column mappings, validate rows and import valid participants
- Review import batches and link unmatched college event names to official events
- College creation, editing, deactivation and searchable college directory
- Participant creation, editing, deactivation and searchable participant directory
- Official event catalogue
- Assign participants to events with Regional/State eligibility and quota checks
- Enter individual student placings and calculate points using the official scoring service
- College standings with level, sport and gender filters
- College fee summaries using the official fee calculation service
- Create rooms, allocate beds to participating colleges and update occupancy
- Add college staff records and assign participating faculty to staff events
- Configure a LAN-hosted Ollama or OpenAI-compatible model server
- Discover available models and chat with the selected model from the mobile app

## Current limitations

The Android client is a mobile-first operator companion, not yet a complete replacement for the desktop operator console. Advanced workbook mapping remains limited to a single detected table per sheet. Android Storage Access Framework is used for workbook and backup selection; these document-picker flows and the import process still require device testing. Local backups are stored in app-private storage and may be removed when the app is uninstalled. Use Export Backup to save a copy to Downloads, Documents or a cloud-storage provider, and Import Backup to restore a previously exported SQLite backup. External document-picker flows still require Android device testing. AI chat requires a separately running compatible model server on the same reachable network; the app does not host or download the model itself. Use a trusted private network because local HTTP is enabled for LAN connectivity. The official event catalogue is read-only on mobile. AI server settings, model discovery and chat are implemented for OpenAI-compatible and Ollama APIs. IPSGM-specific AI actions are not implemented yet.

## Data

The database is stored in Android's app-private data directory. Uninstalling the app may remove its local database. Export a backup to storage outside the app before uninstalling or relying on this device as the only copy of competition data.
