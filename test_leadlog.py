import csv
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

import leadlog


class LeadlogTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        leadlog.CSV_FILE = Path(self.temp_dir.name) / "leads.csv"
        leadlog.LOCK_FILE = Path(self.temp_dir.name) / ".leads.csv.lock"

    def test_add_preserves_reordered_header_and_extra_column(self):
        header = ["note", "value", "source", "booked", "date", "owner"]
        with leadlog.CSV_FILE.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=header)
            writer.writeheader()
            writer.writerow({
                "note": "Kitchen move",
                "value": "450.00",
                "source": "Facebook ad",
                "booked": "yes",
                "date": "2026-12-01",
                "owner": "Pat",
            })

        leadlog.cmd_add(Namespace(
            source="Google search",
            booked="no",
            value=None,
            note="Website caller",
        ))

        with leadlog.CSV_FILE.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        self.assertEqual(reader.fieldnames, header)
        self.assertEqual(rows[0]["source"], "Facebook ad")
        self.assertEqual(rows[0]["value"], "450.00")
        self.assertEqual(rows[0]["owner"], "Pat")
        self.assertEqual(rows[1]["source"], "Google search")
        self.assertEqual(rows[1]["note"], "Website caller")
        self.assertEqual(rows[1]["owner"], "")


if __name__ == "__main__":
    unittest.main()
