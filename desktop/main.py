"""Launch Qt by default, with an explicit fallback for older workflows."""
import sys

if __name__ == "__main__":
    if "--legacy" in sys.argv:
        from legacy_main import main
    else:
        from qt_main import main
    raise SystemExit(main())
