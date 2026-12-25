import json
import unittest
from datetime import datetime, timezone

from app.providers.api_dados import fetch_predictions_for_date


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class ApiDadosAdapterTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
        self.match = {
            "id": "mt_123", "status": "scheduled",
            "kickoff_at": "2026-12-26T15:00:00Z",
            "competition": {"name": "Premier League"},
            "home_team": {"name": "Arsenal"}, "away_team": {"name": "Chelsea"},
        }

    def test_fetches_most_likely_exact_score_for_selected_lagos_date(self):
        calls = []
        def opener(request, timeout):
            calls.append(request.full_url)
            if request.full_url.endswith("/v1/matches?date=2026-12-26&timezone=Africa%2FLagos&status=scheduled&limit=100"):
                return FakeResponse({"data": [self.match], "paging": {"next_cursor": None}})
            return FakeResponse({"data": {"computed_at": "2026-12-25T08:00:00Z", "most_likely_scores": [
                {"score": "1-1", "probability": .12}, {"score": "3-1", "probability": .08},
                {"score": "2-1", "probability": .14},
            ]}, "paging": None})
        rows = fetch_predictions_for_date("2026-12-26", api_key="test-key", now=self.now, opener=opener)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["predicted_score"], "2-1")
        self.assertEqual(rows[0]["provider_id"], "api_dados")
        self.assertEqual(len(calls), 2)

    def test_enforces_safe_per_date_request_budget(self):
        matches = [dict(self.match, id=f"mt_{index}") for index in range(61)]
        def opener(request, timeout):
            return FakeResponse({"data": matches, "paging": {"next_cursor": None}})
        from app.providers.api_dados import ProviderUnavailable
        with self.assertRaises(ProviderUnavailable):
            fetch_predictions_for_date("2026-12-26", api_key="test-key", now=self.now, opener=opener)

    def test_rejects_missing_key(self):
        with self.assertRaises(ValueError):
            fetch_predictions_for_date("2026-12-26", api_key="", now=self.now, opener=lambda *a, **k: None)

    def test_ignores_fixture_without_prediction(self):
        def opener(request, timeout):
            if "/prediction" in request.full_url:
                from urllib.error import HTTPError
                raise HTTPError(request.full_url, 404, "not ready", {}, None)
            return FakeResponse({"data": [self.match], "paging": {"next_cursor": None}})
        rows = fetch_predictions_for_date("2026-12-26", api_key="test-key", now=self.now, opener=opener)
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
