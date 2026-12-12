"""Run a one-off real-data ingestion, model evaluation and forecast audit."""
from __future__ import annotations

import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.jobs.run_daily import main as run_daily


def main() -> int:
    report: dict[str, Any] = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "publishing_enabled": False,
    }
    exit_code = 0

    try:
        report["daily_run"] = run_daily()
    except SystemExit as exc:
        report["fatal_error"] = str(exc)
        report["traceback"] = traceback.format_exc()
        exit_code = 1
    except Exception as exc:  # retain an artifact even when an audit stage fails
        report["fatal_error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
        exit_code = 1
    finally:
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        artifact = Path("artifacts/model-audit.json")
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )

    print(json.dumps(report, indent=2, allow_nan=False))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
