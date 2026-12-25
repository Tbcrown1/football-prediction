import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app.providers.exactscore_ai import ProviderUnavailable, fetch_predictions_for_date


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


class ExactScoreAIAdapterTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
        self.items = [
            {"id": "p1", "competition": "Premier League", "kickoff": "2026-12-26T15:00:00+01:00",
             "home": "Arsenal", "away": "Chelsea", "status": "pending", "market": "score",
             "prediction": {"home": 3, "away": 1}, "updatedAt": "2026-12-25"},
            {"id": "p2", "competition": "Premier League", "kickoff": "2026-12-26T16:00:00+01:00",
             "home": "Everton", "away": "Sunderland", "status": "pending", "market": "btts",
             "prediction": None, "updatedAt": "2026-12-25"},
            {"id": "p3", "competition": "Premier League", "kickoff": "2026-12-27T16:00:00+01:00",
             "home": "Fulham", "away": "Brighton", "status": "pending", "market": "score",
             "prediction": {"home": 1, "away": 2}, "updatedAt": "2026-12-25"},
        ]

    def test_returns_only_pending_exact_scores_for_selected_date(self):
        def opener(request, timeout):
            return FakeResponse({"total": 3, "limit": 100, "offset": 0, "items": self.items})
        rows = fetch_predictions_for_date("2026-12-26", now=self.now, opener=opener)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["predicted_score"], "3-1")
        self.assertEqual(rows[0]["provider_id"], "exactscore_ai")
        self.assertEqual(rows[0]["attribution_url"], "https://exactscoreai.com")

    def test_rejects_incomplete_pagination(self):
        def opener(request, timeout):
            return FakeResponse({"total": 101, "limit": 100, "offset": 0, "items": self.items})
        with self.assertRaises(ProviderUnavailable):
            fetch_predictions_for_date("2026-12-26", now=self.now, opener=opener)

    def test_rejects_naive_clock(self):
        with self.assertRaises(ValueError):
            fetch_predictions_for_date("2026-12-26", now=datetime(2026, 12, 25, 9, 0), opener=lambda *a, **k: None)


if __name__ == "__main__":
    unittest.main()
