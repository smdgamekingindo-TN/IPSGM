from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Callable

REQUEST_EXPORT_BACKUP = 7411
REQUEST_IMPORT_BACKUP = 7412
REQUEST_IMPORT_WORKBOOK = 7413
REQUEST_EXPORT_DIAGNOSTICS = 7414


def _android_classes():
    from jnius import autoclass
    from android import activity

    return (
        autoclass("org.kivy.android.PythonActivity"),
        autoclass("android.content.Intent"),
        activity,
        autoclass,
    )


def _choose_document(request_code: int, action: str, mime_type: str, title: str | None = None):
    PythonActivity, Intent, activity, _autoclass = _android_classes()
    intent = Intent(action)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType(mime_type)
    if title:
        intent.putExtra(Intent.EXTRA_TITLE, title)
    activity.startActivityForResult(intent, request_code)


def _copy_stream(source, destination) -> int:
    copied = 0
    while True:
        chunk = source.read(1024 * 1024)
        if not chunk:
            break
        destination.write(chunk)
        copied += len(chunk)
    destination.flush()
    return copied


def _close_descriptor(descriptor) -> None:
    if descriptor is not None:
        try:
            descriptor.close()
        except Exception:
            pass


def export_backup_to_document(
    source_path: str | Path,
    on_complete: Callable[[str | None, str | None], None],
) -> None:
    """Export a validated SQLite snapshot through Android's document provider."""
    source = Path(source_path)
    PythonActivity, Intent, activity, _autoclass = _android_classes()

    def on_result(request_code, result_code, data):
        if request_code != REQUEST_EXPORT_BACKUP:
            return
        activity.unbind(on_activity_result=on_result)
        if result_code != -1 or data is None or data.getData() is None:
            on_complete(None, "Backup export was cancelled.")
            return

        descriptor = None
        try:
            from mobile.backup import _validate_database

            _validate_database(source)
            expected_size = source.stat().st_size
            resolver = PythonActivity.mActivity.getContentResolver()
            descriptor = resolver.openFileDescriptor(data.getData(), "w")
            if descriptor is None:
                raise OSError("Android could not open the selected destination.")
            fd = descriptor.detachFd()
            descriptor = None
            with os.fdopen(fd, "wb") as destination, source.open("rb") as origin:
                copied_size = _copy_stream(origin, destination)
                try:
                    os.fsync(destination.fileno())
                except OSError:
                    # Some Android document providers expose pipe-backed descriptors.
                    pass
            if copied_size != expected_size or source.stat().st_size != expected_size:
                raise OSError("The backup changed or was not fully copied during export; export it again.")
        except Exception as exc:
            _close_descriptor(descriptor)
            on_complete(None, str(exc))
            return
        _close_descriptor(descriptor)
        on_complete(str(source), None)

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



def export_text_to_document(
    source_path: str | Path,
    on_complete: Callable[[str | None, str | None], None],
    suggested_name: str = "IPSGM-startup-log.txt",
) -> None:
    """Export a plain-text diagnostic report using Android's Save As picker."""
    source = Path(source_path)
    if not source.is_file():
        on_complete(None, "The diagnostic log does not exist yet.")
        return

    PythonActivity, Intent, activity, _autoclass = _android_classes()

    def on_result(request_code, result_code, data):
        if request_code != REQUEST_EXPORT_DIAGNOSTICS:
            return
        activity.unbind(on_activity_result=on_result)
        if result_code != -1 or data is None or data.getData() is None:
            on_complete(None, "Diagnostic export was cancelled.")
            return

        descriptor = None
        try:
            resolver = PythonActivity.mActivity.getContentResolver()
            descriptor = resolver.openFileDescriptor(data.getData(), "w")
            if descriptor is None:
                raise OSError("Android could not open the selected destination.")
            fd = descriptor.detachFd()
            descriptor = None
            with os.fdopen(fd, "wb") as destination, source.open("rb") as origin:
                copied = _copy_stream(origin, destination)
                try:
                    os.fsync(destination.fileno())
                except OSError:
                    pass
            if copied == 0:
                raise OSError("The diagnostic log is empty.")
        except Exception as exc:
            _close_descriptor(descriptor)
            on_complete(None, str(exc))
            return
        _close_descriptor(descriptor)
        on_complete(str(data.getData()), None)

    activity.bind(on_activity_result=on_result)
    try:
        _choose_document(
            REQUEST_EXPORT_DIAGNOSTICS,
            Intent.ACTION_CREATE_DOCUMENT,
            "text/plain",
            suggested_name,
        )
    except Exception:
        activity.unbind(on_activity_result=on_result)
        raise

def _copy_selected_document(
    *,
    request_code: int,
    on_complete: Callable[[str | None, str | None], None],
    prefix: str,
    suffix_from_name: bool = False,
) -> None:
    PythonActivity, Intent, activity, autoclass = _android_classes()

    def on_result(result_request_code, result_code, data):
        if result_request_code != request_code:
            return
        activity.unbind(on_activity_result=on_result)
        if result_code != -1 or data is None or data.getData() is None:
            on_complete(None, "Document selection was cancelled.")
            return

        descriptor = None
        temporary_path = None
        try:
            resolver = PythonActivity.mActivity.getContentResolver()
            uri = data.getData()
            suffix = ".sqlite3"
            if suffix_from_name:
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
                raise OSError("Android could not open the selected document.")
            fd = descriptor.detachFd()
            descriptor = None
            cache = Path(PythonActivity.mActivity.getCacheDir().getAbsolutePath())
            cache.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile(
                prefix=prefix, suffix=suffix, dir=cache, delete=False
            )
            temporary_path = Path(handle.name)
            with os.fdopen(fd, "rb") as origin, handle as destination:
                copied_size = _copy_stream(origin, destination)
                os.fsync(destination.fileno())
            if not temporary_path.is_file() or copied_size == 0 or temporary_path.stat().st_size != copied_size:
                raise OSError("The selected document was empty or could not be copied completely.")
            if request_code == REQUEST_IMPORT_BACKUP:
                from mobile.backup import _validate_database
                _validate_database(temporary_path)
        except Exception as exc:
            _close_descriptor(descriptor)
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            on_complete(None, str(exc))
            return
        _close_descriptor(descriptor)
        on_complete(str(temporary_path), None)

    activity.bind(on_activity_result=on_result)
    try:
        mime_type = "*/*" if suffix_from_name else "application/octet-stream"
        _choose_document(request_code, Intent.ACTION_OPEN_DOCUMENT, mime_type)
    except Exception:
        activity.unbind(on_activity_result=on_result)
        raise


def import_backup_from_document(
    on_complete: Callable[[str | None, str | None], None],
) -> None:
    """Select a backup document and copy it to app cache for validation."""
    _copy_selected_document(
        request_code=REQUEST_IMPORT_BACKUP,
        on_complete=on_complete,
        prefix="ipsgm-import-",
    )


def import_workbook_from_document(
    on_complete: Callable[[str | None, str | None], None],
) -> None:
    """Select an Excel workbook via Android SAF and copy it to app cache."""
    _copy_selected_document(
        request_code=REQUEST_IMPORT_WORKBOOK,
        on_complete=on_complete,
        prefix="ipsgm-workbook-",
        suffix_from_name=True,
    )
