"""Compatibility launcher for both module and original file invocation."""
if __package__ in (None, ""):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.cli.create_database import main


if __name__ == "__main__":
    main()
