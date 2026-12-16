import json
import tempfile
import unittest
from pathlib import Path

import research_data_inventory as inventory


class DataInventoryTests(unittest.TestCase):
    def test_candidate_is_not_claimed_extracted_when_absent(self):
        self.assertNotIn("status", inventory.CURRENTLY_EXTRACTED)
        self.assertIn("status", inventory.CANDIDATES)

    def test_none_and_zero_are_distinct(self):
        values = [None, 0, 90]
        self.assertEqual(sum(value is None for value in values), 1)
        self.assertEqual(sum(value == 0 for value in values), 1)

    def test_history_inventory_counts_keys_without_coercion(self):
        with tempfile.TemporaryDirectory() as directory:
            old_cache = inventory.CACHE
            try:
                inventory.CACHE = Path(directory)
                (Path(directory) / "1.json").write_text(json.dumps({"history": [
                    {"element": 7, "minutes": 0},
                    {"element": 7, "minutes": 90, "news": None},
                ]}))
                result = inventory.local_history_inventory()
            finally:
                inventory.CACHE = old_cache
        self.assertEqual(result["rows"], 2)
        self.assertEqual(result["key_non_null_rows"]["minutes"], 2)
        self.assertEqual(result["key_non_null_rows"]["news"], 1)


if __name__ == "__main__":
    unittest.main()
