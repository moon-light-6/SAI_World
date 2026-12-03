"""Perform the one-time desktop OAuth login for the inbox watcher PC."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from aiworld24.sheets_export import AuthenticationRequired, ExportError, login_desktop_oauth  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Sign this PC into Google Sheets using a desktop OAuth client JSON.")
    parser.add_argument("--config", type=Path, required=True, help="Untracked watcher configuration JSON")
    args = parser.parse_args()
    try:
        token_path = login_desktop_oauth(args.config)
        print(f"[AUTH] Desktop OAuth login succeeded; local token saved at {token_path}")
    except (AuthenticationRequired, ExportError, OSError) as exc:
        parser.exit(2, f"[AUTH] {exc}\n")


if __name__ == "__main__":
    main()
