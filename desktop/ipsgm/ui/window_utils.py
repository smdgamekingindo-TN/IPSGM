from __future__ import annotations

import sys
from pathlib import Path
import tkinter as tk


_APP_ICON_IMAGE = None


def set_app_icon(window, *, default: bool = False) -> None:
    """Apply the IPSGM icon after Tk/CustomTkinter finishes native setup."""
    global _APP_ICON_IMAGE
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    png_path = bundle_root / "assets" / "ipsgm_icon.png"
    ico_path = bundle_root / "assets" / "ipsgm_icon.ico"

    def apply_icon():
        global _APP_ICON_IMAGE
        if not window.winfo_exists():
            return
        try:
            if png_path.is_file():
                image = tk.PhotoImage(file=str(png_path))
                window.wm_iconphoto(default, image)
                window._ipsgm_icon_image = image
                if default:
                    _APP_ICON_IMAGE = image
        except Exception:
            pass
        if sys.platform == "win32":
            try:
                if ico_path.is_file():
                    window.iconbitmap(default=str(ico_path))
            except Exception:
                pass

    # CTk may set its own default icon during construction; apply ours after idle.
    try:
        window.after_idle(apply_icon)
        window.after(350, apply_icon)
    except Exception:
        apply_icon()

def _maximize_when_ready(window) -> None:
    """Apply maximize after the native window has been mapped by the OS."""
    try:
        if not window.winfo_exists():
            return
        try:
            window.state("zoomed")
        except Exception:
            pass
        try:
            window.attributes("-zoomed", True)
        except Exception:
            pass
        # Some Tk/CustomTkinter builds ignore the first maximize request
        # while a withdrawn parent is being restored.
        if window.winfo_width() < window.winfo_screenwidth() * 0.85:
            window.geometry(
                f"{window.winfo_screenwidth()}x{window.winfo_screenheight()}+0+0"
            )
    except Exception:
        pass


def fit_window(window, width: int = 1180, height: int = 760,
               min_width: int = 760, min_height: int = 520,
               margin: float = 0.92, maximize: bool = False) -> None:
    """Size a window consistently, optionally maximizing workspace windows."""
    try:
        window.update_idletasks()
        screen_width = max(1, window.winfo_screenwidth())
        screen_height = max(1, window.winfo_screenheight())
        if maximize:
            # Defer until the native window is mapped; this works for both
            # the root dashboard and CTkToplevel workspaces on Windows.
            window.after(120, lambda: _maximize_when_ready(window))
            return
        target_width = min(width, max(480, int(screen_width * margin)))
        target_height = min(height, max(360, int(screen_height * margin)))
        actual_min_width = min(min_width, target_width)
        actual_min_height = min(min_height, target_height)
        x = max(0, (screen_width - target_width) // 2)
        y = max(0, (screen_height - target_height) // 2)
        window.minsize(actual_min_width, actual_min_height)
        window.geometry(f"{target_width}x{target_height}+{x}+{y}")
    except Exception:
        window.geometry(f"{width}x{height}")
