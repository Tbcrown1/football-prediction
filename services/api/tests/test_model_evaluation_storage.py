import tempfile
import unittest
from pathlib import Path

from app.storage import connect, initialize, save_model_evaluation, latest_model_evaluation


class ModelEvaluationStorageTests(unittest.TestCase):
    def test_latest_evaluation_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            connection = connect(Path(tmp) / "eval.sqlite3")
            initialize(connection)
            self.assertIsNone(latest_model_evaluation(connection))
            report = {"chronological": True, "models": {"poisson": {"brier_score": 0.4}}}
            governance = {"eligible": False, "promoted_model": None}
            save_model_evaluation(connection, 42, report, governance)
            latest = latest_model_evaluation(connection)
            self.assertEqual(latest["match_count"], 42)
            self.assertEqual(latest["report"], report)
            self.assertEqual(latest["governance"], governance)
            connection.close()


if __name__ == "__main__":
    unittest.main()
