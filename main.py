"""IPSGM Android entry point with a visible startup-failure fallback."""
from __future__ import annotations

import logging
import traceback

from mobile.startup_diagnostics import (
    configure_diagnostics,
    install_exception_hooks,
)

install_exception_hooks()
logger = logging.getLogger("ipsgm.launcher")


def show_startup_error(details: str, log_path: str) -> None:
    """Show Python startup failures on screen instead of silently exiting."""
    try:
        from kivy.app import App
        from kivy.uix.boxlayout import BoxLayout
        from kivy.uix.label import Label
        from kivy.uix.textinput import TextInput

        class StartupErrorApp(App):
            title = "IPSGM startup error"

            def build(self):
                layout = BoxLayout(
                    orientation="vertical",
                    padding=12,
                    spacing=10,
                )
                layout.add_widget(Label(
                    text="IPSGM could not start",
                    size_hint_y=None,
                    height=48,
                    font_size="20sp",
                    bold=True,
                ))
                layout.add_widget(Label(
                    text=(
                        "A startup error was recorded. Please send this error "
                        "text to the developer."
                    ),
                    size_hint_y=None,
                    height=56,
                    halign="left",
                    valign="middle",
                ))
                report = TextInput(
                    text=f"{details}\n\nDiagnostic log: {log_path}",
                    readonly=True,
                    multiline=True,
                    font_size="12sp",
                    size_hint=(1, 1),
                )
                layout.add_widget(report)
                return layout

        StartupErrorApp().run()
    except Exception:
        logger.exception("Could not display the startup error screen")
        print(details)


if __name__ == "__main__":
    log_path = ""
    try:
        # Import the app only after exception logging is installed, so missing
        # Python modules and other import-time failures are recorded as well.
        from mobile.main import IPSGMMobileApp

        app = IPSGMMobileApp()
        log_path = str(configure_diagnostics(app.user_data_dir))
        logger.info("Launching IPSGM")
        app.run()
    except Exception:
        details = traceback.format_exc()
        logger.critical("IPSGM launch failed", exc_info=True)
        try:
            if not log_path:
                log_path = str(configure_diagnostics())
            logging.shutdown()
        except Exception:
            pass
        show_startup_error(details, log_path or "Diagnostic log location unavailable")
