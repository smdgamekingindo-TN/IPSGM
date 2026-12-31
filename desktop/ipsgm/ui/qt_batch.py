"""Run a database batch with its own connection and keep Qt processing events."""
from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import QDialog, QProgressBar, QVBoxLayout, QLabel


class _Task(QThread):
    def __init__(self, operation):
        super().__init__()
        self.operation = operation
        self.error = None

    def run(self):
        try:
            self.result = self.operation()
        except Exception as exc:
            self.error = exc


class _BusyDialog(QDialog):
    def reject(self):
        # Escape must not abandon a transaction or destroy a running thread.
        pass


def run_batch(parent, title, message, operation):
    """Only plain data may cross the thread boundary. Keep prompts on the GUI thread."""
    dialog = _BusyDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(message))
    bar = QProgressBar()
    bar.setRange(0, 0)
    bar.setMinimumWidth(275)
    layout.addWidget(bar)
    worker = _Task(operation)
    worker.finished.connect(dialog.accept)
    worker.start()
    dialog.exec()
    worker.wait()
    dialog.deleteLater()
    if worker.error is not None:
        raise worker.error
    return worker.result
