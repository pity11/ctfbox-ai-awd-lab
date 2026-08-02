#!/usr/bin/env python3
"""Set a future CTFBox grace/start/end schedule without exposing secrets."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


def build_schedule(
    now: datetime,
    grace_minutes: int,
    duration_minutes: int,
) -> tuple[datetime, datetime]:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if grace_minutes < 0 or duration_minutes <= 0:
        raise ValueError("grace must be non-negative and duration must be positive")
    start = now.astimezone(timezone.utc) + timedelta(minutes=grace_minutes)
    end = start + timedelta(minutes=duration_minutes)
    return start, end


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path("config.json"))
    parser.add_argument("--grace-minutes", type=int, default=60)
    parser.add_argument("--duration-minutes", type=int, default=180)
    parser.add_argument("--tick-seconds", type=int, default=300)
    parser.add_argument("--flag-expire-ticks", type=int, default=4)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()

    if args.tick_seconds <= 0 or args.flag_expire_ticks <= 0:
        parser.error("tick and flag expiry must be positive")
    data = json.loads(args.config.read_text())
    start, end = build_schedule(
        datetime.now(timezone.utc),
        args.grace_minutes,
        args.duration_minutes,
    )
    data.update(
        {
            "tick_time": args.tick_seconds,
            "flag_expire_ticks": args.flag_expire_ticks,
            "grace_time": args.grace_minutes * 60,
            "start_time": start.isoformat().replace("+00:00", "Z"),
            "end_time": end.isoformat().replace("+00:00", "Z"),
        }
    )
    summary = {
        "config": str(args.config),
        "grace_minutes": args.grace_minutes,
        "duration_minutes": args.duration_minutes,
        "tick_seconds": args.tick_seconds,
        "flag_expire_ticks": args.flag_expire_ticks,
        "start_time": data["start_time"],
        "end_time": data["end_time"],
        "written": args.write,
    }
    if args.write:
        args.config.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
