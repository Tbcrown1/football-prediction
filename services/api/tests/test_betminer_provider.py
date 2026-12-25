import json
import unittest
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs

from app.providers.betminer import fetch_predictions_for_date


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


class BetminerAdapterTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
        self.event = {
            "event_id": "fb_123", "start_time": "2026-12-26T14:00:00Z", "status": "scheduled",
            "competition": {"name": "Premier League"},
            "home": {"name": "Arsenal"}, "away": {"name": "Chelsea"},
        }

    def test_fetches_raw_model_correct_score_for_lagos_date(self):
        calls = []
        def opener(request, timeout):
            calls.append(request.full_url)
            if "/events?" in request.full_url:
                query = parse_qs(urlparse(request.full_url).query)
                if query["date"][0] == "2026-12-25":
                    return FakeResponse({"success": True, "data": [], "meta": {"next_cursor": None}})
                return FakeResponse({"success": True, "data": [self.event], "meta": {"next_cursor": None}})
            return FakeResponse({"success": True, "data": {
                "model_source": "raw",
                "markets": {"CS": [
                    {"selection": "1-1", "model_prob": .12},
                    {"selection": "2-1", "model_prob": .15},
                ]},
            }, "meta": {"generated_at": "2026-12-25T08:00:00Z"}})
        rows = fetch_predictions_for_date("2026-12-26", api_key="test-key", now=self.now, opener=opener)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["predicted_score"], "2-1")
        self.assertEqual(rows[0]["provider_id"], "betminer")
        self.assertEqual(len(calls), 3)

    def test_limits_prediction_calls_to_canonical_fixtures(self):
        calls = []
        def opener(request, timeout):
            calls.append(request.full_url)
            if "/events?" in request.full_url:
                query = parse_qs(urlparse(request.full_url).query)
                rows = [self.event] if query["date"][0] == "2026-12-26" else []
                return FakeResponse({"success": True, "data": rows, "meta": {"next_cursor": None}})
            return FakeResponse({"success": True, "data": {"model_source": "raw", "markets": {"CS": [
                {"selection": "2-1", "model_prob": .15}
            ]}}, "meta": {"generated_at": "2026-12-25T08:00:00Z"}})
        target = [{"competition": "Premier League", "match_date": "2026-12-26",
                   "home_team": "Other FC", "away_team": "Chelsea"}]
        rows = fetch_predictions_for_date("2026-12-26", api_key="key", now=self.now,
                                          opener=opener, target_fixtures=target)
        self.assertEqual(rows, [])
        self.assertEqual(len(calls), 2)

    def test_skips_market_blended_predictions(self):
        def opener(request, timeout):
            if "/events?" in request.full_url:
                query = parse_qs(urlparse(request.full_url).query)
                rows = [self.event] if query["date"][0] == "2026-12-26" else []
                return FakeResponse({"success": True, "data": rows, "meta": {"next_cursor": None}})
            return FakeResponse({"success": True, "data": {"model_source": "blended", "markets": {"CS": [
                {"selection": "1-1", "model_prob": .5}
            ]}}, "meta": {}})
        self.assertEqual(fetch_predictions_for_date("2026-12-26", api_key="key", now=self.now, opener=opener), [])

    def test_rejects_missing_key(self):
        with self.assertRaises(ValueError):
            fetch_predictions_for_date("2026-12-26", api_key="", now=self.now, opener=lambda *a, **k: None)


if __name__ == "__main__":
    unittest.main()
