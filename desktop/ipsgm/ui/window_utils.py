from __future__ import annotations


def fit_window(window, width: int, height: int, min_width: int = 640,
               min_height: int = 480, margin: float = 0.92) -> None:
    """Size a Tk/CustomTkinter window to the usable display area."""
    try:
        window.update_idletasks()
        screen_width = max(1, window.winfo_screenwidth())
        screen_height = max(1, window.winfo_screenheight())
        max_width = max(480, int(screen_width * margin))
        max_height = max(360, int(screen_height * margin))
        target_width = min(width, max_width)
        target_height = min(height, max_height)
        actual_min_width = min(min_width, target_width)
        actual_min_height = min(min_height, target_height)
        x = max(0, (screen_width - target_width) // 2)
        y = max(0, (screen_height - target_height) // 2)
        window.minsize(actual_min_width, actual_min_height)
        window.geometry(f"{target_width}x{target_height}+{x}+{y}")
    except Exception:
        # Geometry fallback must never prevent a window from opening.
        window.geometry(f"{width}x{height}")
