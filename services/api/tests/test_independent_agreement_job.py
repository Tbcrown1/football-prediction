import sqlite3
import unittest
from datetime import datetime, timezone

from app.independent_storage import initialize_independent_storage, list_agreement_publications
from app.jobs.run_independent_agreement import collect_and_publish


class IndependentAgreementJobTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        initialize_independent_storage(self.db)
        self.now = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
        self.fixture = {
            "provider_id": "api_dados", "provider_prediction_id": "mt_1", "provider_fixture_id": "mt_1",
            "competition": "Premier League", "match_date": "2026-12-26",
            "kickoff_time": "2026-12-26T15:00:00+00:00", "home_team": "Arsenal", "away_team": "Chelsea",
            "predicted_score": "3-1", "predicted_score_probability": .14,
            "observed_at": "2026-12-25T09:00:00+00:00", "provider_updated_at": "2026-12-25T08:00:00+00:00",
            "source_url": "https://api-dados.test", "attribution_url": "https://api-dados.test",
        }
        self.betminer = {**self.fixture, "provider_id": "betminer", "provider_prediction_id": "fb_1",
            "provider_fixture_id": "fb_1", "predicted_score_probability": .12}
        self.exactscore = {**self.fixture, "provider_id": "exactscore_ai", "provider_prediction_id": "es_1",
            "provider_fixture_id": None, "predicted_score_probability": None}

    def tearDown(self):
        self.db.close()

    def test_missing_paid_provider_credentials_disable_collection(self):
        result = collect_and_publish(self.db, "2026-12-26", api_dados_key=None, betminer_key="key", now=self.now)
        self.assertFalse(result["enabled"])
        self.assertEqual(result["newly_published"], 0)

    def test_unanimous_three_source_match_is_published_once(self):
        rows = [self.fixture, self.betminer, self.exactscore]
        def fetch_api(*args, **kwargs): return [self.fixture]
        def fetch_bet(*args, **kwargs): return [self.betminer]
        def fetch_exact(*args, **kwargs): return [self.exactscore]
        from unittest.mock import patch
        with patch("app.jobs.run_independent_agreement.fetch_api_dados", side_effect=fetch_api), \
             patch("app.jobs.run_independent_agreement.fetch_betminer", side_effect=fetch_bet), \
             patch("app.jobs.run_independent_agreement.fetch_exactscore_ai", side_effect=fetch_exact):
            result = collect_and_publish(self.db, "2026-12-26", api_dados_key="key", betminer_key="key", now=self.now)
            second = collect_and_publish(self.db, "2026-12-26", api_dados_key="key", betminer_key="key", now=self.now)
        self.assertEqual(result["newly_published"], 1)
        self.assertEqual(second["newly_published"], 0)
        rows = list_agreement_publications(self.db, "2026-12-26")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["agreed_score"], "3-1")
        self.assertEqual(rows[0]["provider_count"], 3)

    def test_dry_run_never_writes_publications(self):
        from unittest.mock import patch
        with patch("app.jobs.run_independent_agreement.fetch_api_dados", return_value=[self.fixture]), \
             patch("app.jobs.run_independent_agreement.fetch_betminer", return_value=[self.betminer]), \
             patch("app.jobs.run_independent_agreement.fetch_exactscore_ai", return_value=[self.exactscore]):
            result = collect_and_publish(self.db, "2026-12-26", api_dados_key="key", betminer_key="key", now=self.now, dry_run=True)
        self.assertEqual(result["would_publish_in_dry_run"], 1)
        self.assertEqual(result["newly_published"], 0)
        self.assertEqual(list_agreement_publications(self.db, "2026-12-26"), [])

    def test_one_provider_disagreement_blocks_initial_publication(self):
        from unittest.mock import patch
        dissent = {**self.exactscore, "predicted_score": "2-1"}
        with patch("app.jobs.run_independent_agreement.fetch_api_dados", return_value=[self.fixture]), \
             patch("app.jobs.run_independent_agreement.fetch_betminer", return_value=[self.betminer]), \
             patch("app.jobs.run_independent_agreement.fetch_exactscore_ai", return_value=[dissent]):
            result = collect_and_publish(self.db, "2026-12-26", api_dados_key="key", betminer_key="key", now=self.now)
        self.assertEqual(result["newly_published"], 0)
        self.assertTrue(result["withheld_reasons"])

    def test_existing_agreement_is_withdrawn_when_provider_later_disagrees(self):
        from unittest.mock import patch
        with patch("app.jobs.run_independent_agreement.fetch_api_dados", return_value=[self.fixture]), \
             patch("app.jobs.run_independent_agreement.fetch_betminer", return_value=[self.betminer]), \
             patch("app.jobs.run_independent_agreement.fetch_exactscore_ai", return_value=[self.exactscore]):
            first = collect_and_publish(self.db, "2026-12-26", api_dados_key="key", betminer_key="key", now=self.now)
        dissent = {**self.exactscore, "predicted_score": "2-1", "provider_prediction_id": "es_2"}
        with patch("app.jobs.run_independent_agreement.fetch_api_dados", return_value=[self.fixture]), \
             patch("app.jobs.run_independent_agreement.fetch_betminer", return_value=[self.betminer]), \
             patch("app.jobs.run_independent_agreement.fetch_exactscore_ai", return_value=[dissent]):
            second = collect_and_publish(self.db, "2026-12-26", api_dados_key="key", betminer_key="key", now=self.now)
        versions = list_agreement_publications(self.db, "2026-12-26")
        latest = max(versions, key=lambda item: item["version"])
        self.assertEqual(first["newly_published"], 1)
        self.assertEqual(second["newly_withdrawn"], 1)
        self.assertEqual(latest["publication_status"], "withdrawn")
        self.assertEqual(latest["withdrawal_reason"], "Exact-score predictions do not unanimously agree.")

    def test_provider_outage_does_not_withdraw_last_verified_agreement(self):
        from unittest.mock import patch
        with patch("app.jobs.run_independent_agreement.fetch_api_dados", return_value=[self.fixture]), \
             patch("app.jobs.run_independent_agreement.fetch_betminer", return_value=[self.betminer]), \
             patch("app.jobs.run_independent_agreement.fetch_exactscore_ai", return_value=[self.exactscore]):
            collect_and_publish(self.db, "2026-12-26", api_dados_key="key", betminer_key="key", now=self.now)
        with patch("app.jobs.run_independent_agreement.fetch_api_dados", return_value=[self.fixture]), \
             patch("app.jobs.run_independent_agreement.fetch_betminer", side_effect=RuntimeError("offline")), \
             patch("app.jobs.run_independent_agreement.fetch_exactscore_ai", return_value=[self.exactscore]):
            result = collect_and_publish(self.db, "2026-12-26", api_dados_key="key", betminer_key="key", now=self.now)
        versions = list_agreement_publications(self.db, "2026-12-26")
        latest = max(versions, key=lambda item: item["version"])
        self.assertTrue(result["provider_errors"])
        self.assertEqual(latest["publication_status"], "published")

    def test_unanimity_restores_a_withdrawn_future_agreement_as_new_version(self):
        from unittest.mock import patch
        dissent = {**self.exactscore, "predicted_score": "2-1", "provider_prediction_id": "es_2"}
        for exact_rows in ([self.exactscore], [dissent], [self.exactscore]):
            with patch("app.jobs.run_independent_agreement.fetch_api_dados", return_value=[self.fixture]), \
                 patch("app.jobs.run_independent_agreement.fetch_betminer", return_value=[self.betminer]), \
                 patch("app.jobs.run_independent_agreement.fetch_exactscore_ai", return_value=exact_rows):
                collect_and_publish(self.db, "2026-12-26", api_dados_key="key", betminer_key="key", now=self.now)
        versions = list_agreement_publications(self.db, "2026-12-26")
        latest = max(versions, key=lambda item: item["version"])
        self.assertEqual(latest["version"], 3)
        self.assertEqual(latest["publication_status"], "published")


if __name__ == "__main__":
    unittest.main()
