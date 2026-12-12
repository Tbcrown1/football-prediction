import unittest
from app.data_quality import (
    audit_match_data, filter_fresh_source_fixtures, rank_fixtures_by_history,
    select_unique_upcoming, unique_completed_history,
)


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


    def test_stale_and_unknown_source_fixtures_are_filtered(self):
        fresh = fixture("fresh")
        fresh["source_url"] = "https://example.test/fresh.json"
        stale = fixture("stale", home="Gamma FC")
        stale["source_url"] = "https://example.test/stale.json"
        eligible, report = filter_fresh_source_fixtures(
            [fresh, stale],
            [
                {"source_url": "https://example.test/fresh.json", "fresh": True},
                {"source_url": "https://example.test/stale.json", "fresh": False},
            ],
        )
        self.assertEqual([row["match_id"] for row in eligible], ["fresh"])
        self.assertEqual(report["fixture_records_with_stale_or_unknown_source"], 1)
        self.assertFalse(report["blocked"])

    def test_fixture_missing_from_latest_source_snapshot_is_filtered(self):
        current = fixture("current")
        current["source_url"] = "https://example.test/league.json"
        current["source_checksum"] = "current-checksum"
        removed = fixture("removed", home="Gamma FC")
        removed["source_url"] = "https://example.test/league.json"
        removed["source_checksum"] = "old-checksum"

        eligible, report = filter_fresh_source_fixtures(
            [current, removed],
            [{
                "source_url": "https://example.test/league.json",
                "fresh": True,
                "checksum": "current-checksum",
            }],
        )

        self.assertEqual([row["match_id"] for row in eligible], ["current"])
        self.assertEqual(
            report["fixture_records_not_in_latest_source_snapshot"],
            1,
        )

    def test_no_fresh_sources_blocks_all_fixture_candidates(self):
        row = fixture("stale")
        row["source_url"] = "https://example.test/stale.json"
        eligible, report = filter_fresh_source_fixtures(
            [row], [{"source_url": row["source_url"], "fresh": False}]
        )
        self.assertEqual(eligible, [])
        self.assertTrue(report["blocked"])

    def test_fixtures_rank_by_strongest_pre_match_team_sample(self):
        history = []
        for index in range(8):
            history.append(fixture(
                f"home-{index}", date=f"2026-10-{index + 1:02d}",
                home="Alpha FC", away=f"Opponent {index}", hg=1, ag=0,
            ))
            history.append(fixture(
                f"away-{index}", date=f"2026-10-{index + 1:02d}",
                home=f"Opponent B{index}", away="Beta FC", hg=0, ag=1,
            ))
        strong = fixture("strong", date="2026-12-20", home="Alpha FC", away="Beta FC")
        weak = fixture("weak", date="2026-12-20", home="New FC", away="New Away FC")
        ranked = rank_fixtures_by_history([weak, strong], history)
        self.assertEqual(ranked[0]["match_id"], "strong")

    def test_training_history_rejects_boolean_scores(self):
        rows = [
            fixture("boolean-score", hg=True, ag=0, home="Gamma FC"),
            fixture("valid-score", hg=2, ag=1),
        ]

        history = unique_completed_history(rows)

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["match_id"], "valid-score")

    def test_training_history_rejects_negative_scores(self):
        rows = [
            fixture("negative-score", hg=-1, ag=0, home="Gamma FC"),
            fixture("valid-score", hg=2, ag=1),
        ]

        history = unique_completed_history(rows)

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["match_id"], "valid-score")


    def test_possible_rescheduled_fixture_is_quarantined(self):
        previous_date = fixture(
            "original-date",
            date="2026-12-10",
            hg=1,
            ag=0,
        )
        moved_date = fixture(
            "new-date",
            date="2026-12-20",
        )
        rows = [previous_date, moved_date]

        report = audit_match_data(rows, forecast_date="2026-12-11")
        history = unique_completed_history(rows)
        selected, selection_report = select_unique_upcoming(
            rows,
            forecast_date="2026-12-11",
        )

        self.assertEqual(report["possible_rescheduled_fixture_groups"], 1)
        self.assertEqual(history, [])
        self.assertEqual(selected, [])
        self.assertEqual(
            selection_report["selection_exclusions"]["possible_reschedules"],
            2,
        )

    def test_conflicting_observations_for_same_fixture_are_not_trusted(self):
        first = fixture("same-id", hg=1, ag=0)
        second = fixture("same-id", hg=2, ag=0)
        first["source_url"] = "https://source-a.test/league"
        second["source_url"] = "https://source-b.test/league"

        report = audit_match_data(
            [first, second],
            forecast_date="2026-12-11",
        )

        self.assertEqual(report["conflicting_result_groups"], 1)
        self.assertEqual(
            unique_completed_history([first, second]),
            [],
        )

if __name__ == "__main__":
    unittest.main()
