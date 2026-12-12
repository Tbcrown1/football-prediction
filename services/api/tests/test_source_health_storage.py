
import tempfile
import unittest
from pathlib import Path

from app.storage import (
    connect,
    initialize,
    save_source_snapshot,
    source_health,
)


class SourceHealthStorageTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "source_health.sqlite3"
        self.connection = connect(db_path)
        initialize(self.connection)

    def tearDown(self):
        self.connection.close()
        self.temp_dir.cleanup()

    def test_failed_attempt_preserves_last_successful_snapshot(self):
        url = "https://example.test/league.json"
        checksum = "successful-checksum-123"

        save_source_snapshot(
            self.connection,
            url,
            checksum,
            120,
        )

        save_source_snapshot(
            self.connection,
            url,
            "",
            0,
            status="failed",
            error="HTTP Error 404: Not Found",
        )

        health = source_health(self.connection)

        self.assertEqual(len(health), 1)

        source = health[0]

        # The last successful snapshot must remain intact.
        self.assertEqual(source["status"], "ok")
        self.assertEqual(source["checksum"], checksum)
        self.assertEqual(source["row_count"], 120)
        self.assertIsNotNone(source["fetched_at"])

        # The latest failed attempt must also be visible.
        self.assertEqual(source["last_attempt_status"], "failed")
        self.assertEqual(
            source["last_error"],
            "HTTP Error 404: Not Found",
        )
        self.assertIsNotNone(source["last_attempt_at"])

        # Freshness uses the last successful fetch.
        self.assertTrue(source["fresh"])

    def test_first_failed_attempt_has_no_successful_snapshot(self):
        url = "https://example.test/missing-league.json"

        save_source_snapshot(
            self.connection,
            url,
            "",
            0,
            status="failed",
            error="HTTP Error 404: Not Found",
        )

        health = source_health(self.connection)

        self.assertEqual(len(health), 1)

        source = health[0]

        self.assertEqual(source["status"], "failed")
        self.assertEqual(source["last_attempt_status"], "failed")
        self.assertEqual(
            source["last_error"],
            "HTTP Error 404: Not Found",
        )

        self.assertIsNone(source["fetched_at"])
        self.assertIsNone(source["age_hours"])
        self.assertFalse(source["fresh"])

    def test_successful_retry_clears_previous_error(self):
        url = "https://example.test/league.json"

        save_source_snapshot(
            self.connection,
            url,
            "",
            0,
            status="failed",
            error="Temporary network failure",
        )

        save_source_snapshot(
            self.connection,
            url,
            "new-successful-checksum",
            85,
            status="ok",
        )

        health = source_health(self.connection)
        source = health[0]

        self.assertEqual(source["status"], "ok")
        self.assertEqual(source["last_attempt_status"], "ok")
        self.assertIsNone(source["last_error"])
        self.assertEqual(source["checksum"], "new-successful-checksum")
        self.assertEqual(source["row_count"], 85)
        self.assertTrue(source["fresh"])


if __name__ == "__main__":
    unittest.main()
