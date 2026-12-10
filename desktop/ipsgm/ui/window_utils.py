from __future__ import annotations


def fit_window(window, width: int = 1180, height: int = 760,
               min_width: int = 760, min_height: int = 520,
               margin: float = 0.92, maximize: bool = False) -> None:
    """Size a window consistently, optionally maximizing workspace windows.

    Modal dialogs should keep their requested compact dimensions. Main
    application/workspace windows pass maximize=True.
    """
    try:
        window.update_idletasks()
        screen_width = max(1, window.winfo_screenwidth())
        screen_height = max(1, window.winfo_screenheight())
        if maximize:
            # Tk uses "zoomed" on Windows and most Linux window managers.
            try:
                window.state("zoomed")
                return
            except Exception:
                # Fallback for window managers without a zoomed state.
                window.geometry(f"{screen_width}x{screen_height}+0+0")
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
