import unittest
from datetime import datetime, timezone

from research_phase5_pilot import nearest_events, snapshot_timestamp


class Phase5PilotTests(unittest.TestCase):
    def test_snapshot_path_timestamp_is_utc(self):
        self.assertEqual(snapshot_timestamp("cache/2024/10/18/0631.json.xz"), datetime(2024, 10, 18, 6, 31, tzinfo=timezone.utc))

    def test_as_of_requires_strictly_earlier_snapshot(self):
        events = [{"id": 8, "deadline_time": "2024-10-18T07:00:00Z", "finished": False, "data_checked": False}]
        nearest = nearest_events({"events": events}, datetime(2024, 10, 18, 6, 31, tzinfo=timezone.utc))
        self.assertTrue(nearest[0]["snapshot_strictly_before_deadline"])
        equal = nearest_events({"events": events}, datetime(2024, 10, 18, 7, 0, tzinfo=timezone.utc))
        self.assertFalse(equal[0]["snapshot_strictly_before_deadline"])


if __name__ == "__main__":
    unittest.main()
