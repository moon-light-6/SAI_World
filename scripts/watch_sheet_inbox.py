"""Watch direct child folders of sheet_inbox and export completed local runs."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from aiworld24.sheet_inbox import InboxWatcher  # noqa: E402
from aiworld24.sheets_export import ExportError, load_config  # noqa: E402


def _configured_path(value: str, config_path: Path) -> Path:
    path = Path(os.path.expandvars(value)).expanduser()
    return path if path.is_absolute() else config_path.parent / path


def _local_state_path(config: dict, config_path: Path, watch: dict) -> Path:
    """Keep delivery state on the watcher PC, separated by destination sheet."""
    state = watch.get("state_file")
    if isinstance(state, str) and state:
        return _configured_path(state, config_path)
    local_app_data = os.getenv("LOCALAPPDATA")
    root = Path(local_app_data) if local_app_data else config_path.parent / ".sheets_state"
    spreadsheet_id = str(config["spreadsheet_id"])
    return root / "SAI_World" / "sheet_inbox_state" / f"{spreadsheet_id}.json"


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description="Watch completed AI World logs and send them from this PC only.")
    parser.add_argument("--config", type=Path, required=True, help="Untracked Google Sheets watcher JSON config")
    parser.add_argument("--inbox", type=Path, default=None, help="Direct-child run folder inbox (default: config watch.inbox_dir or sheet_inbox)")
    parser.add_argument("--poll-seconds", type=float, default=None, help="Polling interval (default: config or 5)")
    parser.add_argument("--stable-seconds", type=float, default=None, help="Unchanged-file wait time (default: config or 10)")
    parser.add_argument("--once", action="store_true", help="Scan once and exit; useful for diagnostics")
    args = parser.parse_args()
    try:
        config, config_path = load_config(args.config)
        watch = config.get("watch", {})
        if not isinstance(watch, dict):
            raise ExportError("watch must be an object when configured")
        inbox_value = str(args.inbox) if args.inbox is not None else str(watch.get("inbox_dir", "sheet_inbox"))
        inbox = _configured_path(inbox_value, config_path)
        state_path = _local_state_path(config, config_path, watch)
        watcher = InboxWatcher(
            inbox=inbox,
            config_path=config_path,
            poll_seconds=args.poll_seconds if args.poll_seconds is not None else float(watch.get("poll_seconds", 5)),
            stability_seconds=args.stable_seconds if args.stable_seconds is not None else float(watch.get("stability_seconds", 10)),
            state_path=state_path,
            state_scope=str(config["spreadsheet_id"]),
        )
        if args.once:
            watcher.scan_once()
        else:
            watcher.run_forever()
    except (ExportError, OSError, ValueError) as exc:
        parser.exit(2, f"[FAILED] {exc}\n")


if __name__ == "__main__":
    main()
