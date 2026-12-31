import unittest
from unittest.mock import MagicMock, patch

from app.jobs import run_daily


class DailyRunnerTests(unittest.TestCase):
    def test_reports_existing_publication_count_after_idempotent_step(self):
        connection = MagicMock()
        publication = {"published": False, "published_count": 0, "newly_published_count": 0}
        today_status = {"published": True, "published_count": 10}
        with (
            patch.object(run_daily, "ingest", return_value={"sources_ok": 23}),
            patch.object(run_daily, "evaluate", return_value={"governance": {"eligible": True}}),
            patch.object(run_daily, "_recent_evaluation", return_value=None),
            patch.object(run_daily, "generate_forecasts", return_value={"candidate_forecasts_generated": 50}),
            patch.object(run_daily, "connect", return_value=connection),
            patch.object(run_daily, "initialize"),
            patch.object(run_daily, "initialize_archive"),
            patch.object(run_daily, "publish_eligible_forecasts", return_value=publication),
            patch.object(run_daily, "publication_status", return_value=today_status),
            patch.object(run_daily, "settled_forecast_performance", return_value={"evaluated": False}),
            patch.object(run_daily, "save_forecast_performance"),
        ):
            result = run_daily.main()

        self.assertTrue(result["published_today"])
        self.assertEqual(result["published_count_today"], 10)
        self.assertEqual(result["publication"]["newly_published_count"], 0)
        connection.close.assert_called_once()

    def test_stops_when_no_sources_refresh(self):
        with patch.object(run_daily, "ingest", return_value={"sources_ok": 0}):
            with self.assertRaises(SystemExit):
                run_daily.main()


if __name__ == "__main__":
    unittest.main()
