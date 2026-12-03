"""Preview or send one completed local run directory to Google Sheets."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from aiworld24.sheets_export import ExportError, aggregate_run, load_config, preview, team_preview, upload_run  # noqa: E402


def main() -> None:
    # A saved reflection can contain a language outside a Windows console code
    # page. Keep dry-run usable instead of failing after local aggregation.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description="Export one completed AI World log directory to configured Google Sheets cells.")
    parser.add_argument("run_dir", type=Path, help="Actual completed run directory containing meta.json and truth.jsonl")
    parser.add_argument("--config", type=Path, default=None, help="Untracked Google Sheets export JSON config")
    parser.add_argument("--dry-run", action="store_true", help="Read local logs only; do not authenticate or call Google")
    args = parser.parse_args()
    try:
        aggregate = aggregate_run(args.run_dir)
        if args.dry_run:
            config = load_config(args.config)[0] if args.config else None
            output = team_preview(args.run_dir, config) if config and config.get("schema") == "team_v1" else preview(aggregate, config)
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return
        if not args.config:
            raise ExportError("--config is required when sending (use --dry-run for a local preview)")
        print(json.dumps(upload_run(args.run_dir, args.config), ensure_ascii=False, indent=2))
    except (ExportError, OSError) as exc:
        parser.exit(2, f"error: {exc}\n")


if __name__ == "__main__":
    main()
