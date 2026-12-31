import json
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from app.data_quality import select_unique_upcoming, stale_competitions
from app.ingestion import football_data_org as fdo
from app.models.advanced import decay_matrix, fit_decay_dixon_coles, margin_elo


def row(day, home, away, hg=None, ag=None, **extra):
    return {
        "match_id": f"{day}-{home}-{away}", "competition": "L", "season": "2026-27",
        "match_date": day, "home_team": home, "away_team": away,
        "home_goals": hg, "away_goals": ag, "kickoff_time": None, **extra,
    }


def history():
    teams = ["A", "B", "C", "D", "E", "F"]
    rows, day = [], date(2025, 8, 1)
    for _ in range(4):
        for home in teams:
            for away in teams:
                if home != away:
                    day += timedelta(days=1)
                    rows.append(row(day.isoformat(), home, away, 3 if home == "A" else 1, 0 if home == "A" else 1))
    return rows


class StaleResultTests(unittest.TestCase):
    def test_missing_block_of_results_blocks_league(self):
        rows = [row(f"2026-10-{d:02d}", f"H{d}", f"A{d}") for d in range(1, 29)]
        self.assertEqual(stale_competitions(rows, forecast_date="2026-12-31"), {"L"})

    def test_a_few_postponements_are_tolerated(self):
        rows = [row(f"2026-12-{d:02d}", f"H{d}", f"A{d}", 1, 0) for d in range(1, 19)]
        rows += [row("2026-12-19", "X", "Y"), row("2026-12-20", "W", "Z")]
        self.assertEqual(stale_competitions(rows, forecast_date="2026-12-31"), set())


class SameDayTests(unittest.TestCase):
    def test_same_day_needs_a_future_timezone_aware_kickoff(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 31, 10, tzinfo=timezone.utc)
        rows = [
            row("2026-12-31", "A", "B", kickoff_time="2026-12-31T15:00:00+00:00"),
            row("2026-12-31", "C", "D", kickoff_time="2026-12-31T08:00:00+00:00"),
            row("2026-12-31", "E", "F", kickoff_time="15:00"),
        ]
        selected, _ = select_unique_upcoming(rows, forecast_date="2026-12-31", now=now)
        self.assertEqual([item["home_team"] for item in selected], ["A"])


class AdvancedModelTests(unittest.TestCase):
    def test_probabilities_are_valid_and_favour_the_stronger_team(self):
        rows = history()
        fixture = row("2026-12-31", "A", "B")
        model = fit_decay_dixon_coles(rows, "L", as_of="2026-12-31")
        _, _, matrix = decay_matrix(fixture, model)
        self.assertAlmostEqual(sum(cell["probability"] for cell in matrix), 1.0)
        elo = margin_elo(fixture, rows)
        self.assertAlmostEqual(elo["home_win"] + elo["draw"] + elo["away_win"], 1.0)
        self.assertGreater(elo["home_win"], elo["away_win"])

    def test_fit_ignores_results_on_or_after_the_target_date(self):
        rows = history()
        base = fit_decay_dixon_coles(rows, "L", as_of="2026-12-31")
        later = rows + [row("2026-12-31", "B", "A", 9, 0), row("2027-01-05", "B", "A", 9, 0)]
        self.assertEqual(base, fit_decay_dixon_coles(later, "L", as_of="2026-12-31"))


class PrimaryFeedTests(unittest.TestCase):
    KNOWN = {"FC Barcelona", "RCD Espanyol de Barcelona", "Arsenal FC", "Chelsea FC"}

    def payload(self, home, away, status="TIMED"):
        return json.dumps({"matches": [{
            "status": status, "utcDate": "2027-01-02T23:30:00Z",
            "homeTeam": {"name": home}, "awayTeam": {"name": away},
            "score": {"fullTime": {"home": None, "away": None}},
        }]})

    def parse(self, raw):
        return fdo.parse_matches(raw, competition="L", season="2026-27", url="u", known_teams=self.KNOWN)

    def test_uses_nigeria_date_and_aware_kickoff(self):
        rows = self.parse(self.payload("Arsenal FC", "Chelsea FC"))
        self.assertEqual(rows[0]["match_date"], "2027-01-03")
        self.assertTrue(rows[0]["kickoff_time"].endswith("+00:00"))

    def test_city_name_does_not_merge_two_clubs(self):
        rows = self.parse(self.payload("RCD Espanyol de Barcelona", "FC Barcelona"))
        self.assertEqual((rows[0]["home_team"], rows[0]["away_team"]),
                         ("RCD Espanyol de Barcelona", "FC Barcelona"))

    def test_unknown_team_rejects_the_league(self):
        with self.assertRaises(fdo.SourceError):
            self.parse(self.payload("Unheard Of Town", "Chelsea FC"))


class PublicationCapTests(unittest.TestCase):
    """End to end on the SQLite backend: ten a date, most confident first."""

    def test_later_runs_never_exceed_ten_or_replace_picks(self):
        from tests.test_publication import ForecastPublicationTests
        from app.forecast_archive import forecast_id, save_forecast_snapshots
        from app.publication import list_published_forecasts_for_match_date, publish_eligible_forecasts
        from app.time_utils import forecast_calendar_date

        case = ForecastPublicationTests("test_match_date_lookup_returns_empty_for_an_unpublished_date")
        case.setUp()
        try:
            case.add_evaluation()
            base = case.add_candidate()
            match_date = base["forecast"]["match_date"]

            def add(prefix, count, probability):
                records = []
                for index in range(count):
                    record = json.loads(json.dumps(base))
                    match_id = f"{prefix}-{index}"
                    record.update(match_id=match_id, home_team=f"{match_id}h", away_team=f"{match_id}a",
                                  forecast_id=forecast_id(match_id, base["model_version"], forecast_calendar_date()))
                    record["forecast"]["poisson"] = {"home_win": probability, "draw": 0.9 - probability, "away_win": 0.1}
                    records.append(record)
                save_forecast_snapshots(case.connection, records)

            add("first", 14, 0.6)
            add("weak", 3, 0.45)
            publish_eligible_forecasts(case.connection)
            first = list_published_forecasts_for_match_date(case.connection, match_date=match_date)
            add("better", 5, 0.8)
            second_run = publish_eligible_forecasts(case.connection)
            second = list_published_forecasts_for_match_date(case.connection, match_date=match_date)

            # A record written by the previous version must stay and be counted.
            legacy = [dict(item) for item in second]
            for item in legacy:
                item.pop("policy_version")
            case.connection.execute("DELETE FROM published_forecasts")
            for item in legacy:
                case.connection.execute(
                    "INSERT INTO published_forecasts (publication_id, match_id, forecast_date, published_at, model_name, payload_json)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    ("old-" + item["match_id"], item["match_id"], item["forecast_date"],
                     item["published_at"], item["model"], json.dumps(item)))
            self.assertEqual(publish_eligible_forecasts(case.connection)["newly_published_count"], 0)
            self.assertEqual(
                len(list_published_forecasts_for_match_date(case.connection, match_date=match_date)), 10)

            self.assertEqual(len(first), 10)
            self.assertEqual(second_run["newly_published_count"], 0)
            self.assertEqual([i["match_id"] for i in first], [i["match_id"] for i in second])
            self.assertTrue(all(item["confidence"] >= 0.5 for item in second))
        finally:
            case.tearDown()


if __name__ == "__main__":
    unittest.main()
