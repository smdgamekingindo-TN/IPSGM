from __future__ import annotations


def fit_window(window, width: int = 1180, height: int = 760,
               min_width: int = 760, min_height: int = 520,
               margin: float = 0.92) -> None:
    """Apply one consistent workspace size while respecting small displays.

    Callers may retain their legacy width/height arguments; all application
    workspaces now use the same standard target dimensions.
    """
    try:
        window.update_idletasks()
        screen_width = max(1, window.winfo_screenwidth())
        screen_height = max(1, window.winfo_screenheight())
        target_width = min(1180, max(480, int(screen_width * margin)))
        target_height = min(760, max(360, int(screen_height * margin)))
        actual_min_width = min(760, target_width)
        actual_min_height = min(520, target_height)
        x = max(0, (screen_width - target_width) // 2)
        y = max(0, (screen_height - target_height) // 2)
        window.minsize(actual_min_width, actual_min_height)
        window.geometry(f"{target_width}x{target_height}+{x}+{y}")
    except Exception:
        window.geometry("1180x760")
