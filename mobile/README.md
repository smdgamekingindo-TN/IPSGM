# IPSGM Android

Touch-first Android client using the existing IPSGM SQLite database and domain services.

## Build

```bash
cd mobile
buildozer android debug
```

The first build downloads the Android SDK/NDK and Python-for-Android toolchain. Later builds reuse the cache.

## Current mobile scope

The initial mobile shell provides a touch-friendly dashboard, searchable college and participant lists, event catalogue, and recent result view. It is a mobile foundation, not yet full feature parity: participant editing/import, event assignment, fees, accommodation, and Add Points entry still need dedicated mobile screens.
