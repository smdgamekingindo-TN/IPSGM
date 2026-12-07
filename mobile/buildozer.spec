[app]
title = IPSGM
package.name = ipsgm
package.domain = org.arcorganization
source.dir = ..
source.include_exts = py,kv,sql,txt,json
source.exclude_dirs = .git,.github,.venv,venv,__pycache__,tests,bin,build,dist
version = 0.1.0
requirements = python3,kivy,openpyxl
orientation = portrait
fullscreen = 0
android.permissions = INTERNET, ACCESS_NETWORK_STATE
android.manifest_application_arguments = android:usesCleartextTraffic="true"
android.api = 34
android.minapi = 23
android.ndk = 25b
p4a.branch = develop
p4a.commit = 3762c88c56e3443efb8eba2a02a2604b680240fd
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
android.allow_backup = True
android.enable_androidx = True

[buildozer]
log_level = 2
warn_on_root = 1
