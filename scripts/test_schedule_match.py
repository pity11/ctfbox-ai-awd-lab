import importlib.util
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path


MODULE_PATH = Path(__file__).with_name("schedule_match.py")
SPEC = importlib.util.spec_from_file_location("ctfbox_schedule_match", MODULE_PATH)
schedule = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = schedule
SPEC.loader.exec_module(schedule)


class ScheduleTests(unittest.TestCase):
    def test_build_schedule(self):
        now = datetime(2026, 8, 2, 0, 0, tzinfo=timezone.utc)
        start, end = schedule.build_schedule(now, 60, 180)
        self.assertEqual(start.isoformat(), "2026-08-02T01:00:00+00:00")
        self.assertEqual(end.isoformat(), "2026-08-02T04:00:00+00:00")

    def test_invalid_duration(self):
        now = datetime(2026, 8, 2, 0, 0, tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            schedule.build_schedule(now, 60, 0)


if __name__ == "__main__":
    unittest.main()
