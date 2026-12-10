from __future__ import annotations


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
