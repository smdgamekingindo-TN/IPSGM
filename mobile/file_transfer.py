from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Callable

REQUEST_EXPORT_BACKUP = 7411
REQUEST_IMPORT_BACKUP = 7412
REQUEST_IMPORT_WORKBOOK = 7413


def _android_classes():
    from jnius import autoclass
    from android import activity

    return (
        autoclass("org.kivy.android.PythonActivity"),
        autoclass("android.content.Intent"),
        activity,
    )


def _choose_document(request_code: int, action: str, mime_type: str, title: str | None = None):
    PythonActivity, Intent, activity = _android_classes()
    intent = Intent(action)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType(mime_type)
    if title:
        intent.putExtra(Intent.EXTRA_TITLE, title)
    activity.startActivityForResult(intent, request_code)


def export_backup_to_document(source_path: str | Path, on_complete: Callable[[str | None, str | None], None]) -> None:
    """Ask Android where to save a backup, then copy it through the granted content URI."""
    source = Path(source_path)
    PythonActivity, Intent, activity = _android_classes()

    def on_result(request_code, result_code, data):
        if request_code != REQUEST_EXPORT_BACKUP:
            return
        activity.unbind(on_activity_result=on_result)
        if result_code != -1 or data is None or data.getData() is None:
            on_complete(None, "Backup export was cancelled.")
            return
        descriptor = None
        try:
            resolver = PythonActivity.mActivity.getContentResolver()
            descriptor = resolver.openFileDescriptor(data.getData(), "w")
            if descriptor is None:
                raise OSError("Android could not open the selected destination.")
            fd = descriptor.detachFd()
            with os.fdopen(fd, "wb") as destination, source.open("rb") as origin:
                shutil.copyfileobj(origin, destination, length=1024 * 1024)
            on_complete(str(source), None)
        except Exception as exc:
            on_complete(None, str(exc))
        finally:
            if descriptor is not None:
                try:
                    descriptor.close()
                except Exception:
                    pass

    activity.bind(on_activity_result=on_result)
    try:
        _choose_document(
            REQUEST_EXPORT_BACKUP,
            Intent.ACTION_CREATE_DOCUMENT,
            "application/vnd.sqlite3",
            source.name,
        )
    except Exception:
        activity.unbind(on_activity_result=on_result)
        raise


def import_backup_from_document(on_complete: Callable[[str | None, str | None], None]) -> None:
    """Ask Android for a backup document and copy it to a temporary local file."""
    PythonActivity, Intent, activity = _android_classes()

    def on_result(request_code, result_code, data):
        if request_code != REQUEST_IMPORT_BACKUP:
            return
        activity.unbind(on_activity_result=on_result)
        if result_code != -1 or data is None or data.getData() is None:
            on_complete(None, "Backup import was cancelled.")
            return
        descriptor = None
        temporary_path = None
        try:
            resolver = PythonActivity.mActivity.getContentResolver()
            descriptor = resolver.openFileDescriptor(data.getData(), "r")
            if descriptor is None:
                raise OSError("Android could not open the selected backup.")
            fd = descriptor.detachFd()
            cache = Path(PythonActivity.mActivity.getCacheDir().getAbsolutePath())
            cache.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile(
                prefix="ipsgm-import-", suffix=".sqlite3", dir=cache, delete=False
            )
            temporary_path = Path(handle.name)
            with os.fdopen(fd, "rb") as origin, handle as destination:
                shutil.copyfileobj(origin, destination, length=1024 * 1024)
            on_complete(str(temporary_path), None)
        except Exception as exc:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            on_complete(None, str(exc))
        finally:
            if descriptor is not None:
                try:
                    descriptor.close()
                except Exception:
                    pass

    activity.bind(on_activity_result=on_result)
    try:
        _choose_document(
            REQUEST_IMPORT_BACKUP,
            Intent.ACTION_OPEN_DOCUMENT,
            "application/octet-stream",
        )
    except Exception:
        activity.unbind(on_activity_result=on_result)
        raise


def import_workbook_from_document(on_complete: Callable[[str | None, str | None], None]) -> None:
    """Select an Excel workbook via Android SAF and copy it to app cache."""
    PythonActivity, Intent, activity = _android_classes()

    def on_result(request_code, result_code, data):
        if request_code != REQUEST_IMPORT_WORKBOOK:
            return
        activity.unbind(on_activity_result=on_result)
        if result_code != -1 or data is None or data.getData() is None:
            on_complete(None, "Workbook selection was cancelled.")
            return
        descriptor = None
        temporary_path = None
        try:
            resolver = PythonActivity.mActivity.getContentResolver()
            uri = data.getData()
            OpenableColumns = autoclass("android.provider.OpenableColumns")
            cursor = resolver.query(uri, None, None, None, None)
            display_name = ""
            if cursor is not None:
                try:
                    if cursor.moveToFirst():
                        name_index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        if name_index >= 0:
                            display_name = str(cursor.getString(name_index) or "")
                finally:
                    cursor.close()
            suffix = Path(display_name).suffix.lower()
            if suffix not in {".xlsx", ".xlsm"}:
                raise ValueError("Choose a file with an .xlsx or .xlsm extension.")
            descriptor = resolver.openFileDescriptor(uri, "r")
            if descriptor is None:
                raise OSError("Android could not open the selected workbook.")
            fd = descriptor.detachFd()
            cache = Path(PythonActivity.mActivity.getCacheDir().getAbsolutePath())
            cache.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile(
                prefix="ipsgm-workbook-", suffix=suffix, dir=cache, delete=False
            )
            temporary_path = Path(handle.name)
            with os.fdopen(fd, "rb") as origin, handle as destination:
                shutil.copyfileobj(origin, destination, length=1024 * 1024)
            on_complete(str(temporary_path), None)
        except Exception as exc:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            on_complete(None, str(exc))
        finally:
            if descriptor is not None:
                try:
                    descriptor.close()
                except Exception:
                    pass

    activity.bind(on_activity_result=on_result)
    try:
        _choose_document(
            REQUEST_IMPORT_WORKBOOK,
            Intent.ACTION_OPEN_DOCUMENT,
            "*/*",
        )
    except Exception:
        activity.unbind(on_activity_result=on_result)
        raise
