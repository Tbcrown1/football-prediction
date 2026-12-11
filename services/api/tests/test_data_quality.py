import unittest
from app.data_quality import audit_match_data, select_unique_upcoming, unique_completed_history


def fixture(match_id, *, date="2026-12-12", home="Alpha FC", away="Beta FC",
            hg=None, ag=None, competition="Test League"):
    return {
        "match_id": match_id, "competition": competition, "season": "2026-27",
        "match_date": date, "kickoff_time": "15:00", "home_team": home,
        "away_team": away, "home_goals": hg, "away_goals": ag,
    }


class FixtureDataQualityTests(unittest.TestCase):
    def test_duplicate_names_ignore_case_and_extra_whitespace(self):
        rows = [fixture("a"), fixture("b", home=" alpha   fc ")]
        selected, report = select_unique_upcoming(rows, forecast_date="2026-12-11")
        self.assertEqual(len(selected), 1)
        self.assertEqual(report["duplicate_fixture_groups"], 1)
        self.assertEqual(report["selection_exclusions"]["duplicate_records"], 1)

    def test_conflicting_final_scores_are_excluded(self):
        rows = [fixture("a", hg=1, ag=0), fixture("b", hg=2, ag=0)]
        selected, report = select_unique_upcoming(rows, forecast_date="2026-12-11")
        self.assertEqual(selected, [])
        self.assertEqual(report["conflicting_result_groups"], 1)

    def test_identical_completed_duplicate_is_not_selected(self):
        rows = [fixture("a", hg=1, ag=0), fixture("b", hg=1, ag=0)]
        selected, _ = select_unique_upcoming(rows, forecast_date="2026-12-11")
        self.assertEqual(selected, [])

    def test_mixed_completed_and_unplayed_duplicate_is_excluded(self):
        rows = [fixture("scheduled"), fixture("settled", hg=1, ag=0)]
        selected, report = select_unique_upcoming(rows, forecast_date="2026-12-11")
        self.assertEqual(selected, [])
        self.assertEqual(report["conflicting_result_groups"], 1)

    def test_same_day_fixture_is_withheld_without_timezone_contract(self):
        rows = [fixture("today", date="2026-12-11")]
        selected, report = select_unique_upcoming(rows, forecast_date="2026-12-11")
        self.assertEqual(selected, [])
        self.assertEqual(report["future_unplayed_records"], 0)

    def test_invalid_identity_and_partial_score_are_reported(self):
        rows = [
            fixture("bad-date", date="not-a-date"),
            fixture("partial", hg=1, ag=None, date="2026-12-12"),
        ]
        report = audit_match_data(rows, forecast_date="2026-12-11")
        self.assertEqual(report["invalid_fixture_identity_records"], 1)
        self.assertEqual(report["invalid_score_records"], 1)

    def test_future_unplayed_fixture_is_selected_once(self):
        rows = [fixture("a"), fixture("b", home="Alpha FC ")]
        selected, _ = select_unique_upcoming(rows, forecast_date="2026-12-11")
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["match_id"], "a")

    def test_training_history_collapses_identical_completed_duplicates(self):
        rows = [fixture("a", hg=2, ag=1), fixture("b", hg=2, ag=1)]
        history = unique_completed_history(rows)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["match_id"], "a")

    def test_training_history_excludes_conflicting_and_mixed_duplicates(self):
        rows = [
            fixture("a", hg=2, ag=1),
            fixture("b", hg=1, ag=0),
            fixture("scheduled"),
            fixture("settled", hg=1, ag=0),
        ]
        self.assertEqual(unique_completed_history(rows), [])


if __name__ == "__main__":
    unittest.main()
