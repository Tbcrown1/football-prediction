import unittest
from datetime import date
from app.ingestion.openfootball import (
    SourceSpec,
    default_sources,
    parse_football_txt,
    parse_openfootball_json,
)


class OpenFootballIngestionTests(unittest.TestCase):
    def test_default_nigeria_sources_are_limited_to_verified_seasons(self):
        sources = default_sources(date(2026, 12, 12))
        nigeria = [
            source for source in sources
            if source.competition == "Nigeria Professional Football League"
        ]

        self.assertEqual(
            [source.season for source in nigeria],
            ["2023-24", "2024-25", "2025-26"],
        )
        self.assertTrue(
            all(source.url.endswith(f"{source.season}_ng1.txt") for source in nigeria)
        )

    def test_verified_european_league_catalogue_covers_four_seasons(self):
        sources = default_sources(date(2026, 12, 12))
        expected = {
            "English Premier League": "en.1",
            "English Championship": "en.2",
            "German Bundesliga": "de.1",
            "Spanish La Liga": "es.1",
            "Italian Serie A": "it.1",
            "French Ligue 1": "fr.1",
            "Dutch Eredivisie": "nl.1",
            "Portuguese Primeira Liga": "pt.1",
        }
        for competition, code in expected.items():
            selected = [source for source in sources if source.competition == competition]
            self.assertEqual(
                [source.season for source in selected],
                ["2023-24", "2024-25", "2025-26", "2026-27"],
            )
            self.assertTrue(
                all(source.url.endswith(f"/{source.season}/{code}.json") for source in selected)
            )

    def test_json_completed_and_scheduled_matches(self):
        spec = SourceSpec("Test League", "2026-27", "https://example.test/league.json", "json")
        raw = """{
          "matches": [
            {"date":"2026-08-01","time":"15:00","team1":"Alpha FC","team2":"Beta FC","score":{"ft":[2,1]}},
            {"date":"2026-08-08","team1":"Gamma FC","team2":"Delta FC"}
          ]
        }"""
        rows = parse_openfootball_json(raw, spec)
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0]["home_goals"], rows[0]["away_goals"]), (2, 1))
        self.assertIsNone(rows[1]["home_goals"])
        self.assertEqual(rows[0]["kickoff_time"], "15:00")

    def test_json_parser_rejects_boolean_scores(self):
        spec = SourceSpec(
            "Test League",
            "2026-27",
            "https://example.test/league.json",
            "json",
        )
        raw = """{
          "matches": [
            {"date":"2026-08-01","team1":"Alpha FC","team2":"Beta FC","score":{"ft":[true,1]}},
            {"date":"2026-08-02","team1":"Gamma FC","team2":"Delta FC","score":{"ft":[2,false]}}
          ]
        }"""

        rows = parse_openfootball_json(raw, spec)

        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0]["home_goals"])
        self.assertIsNone(rows[0]["away_goals"])
        self.assertIsNone(rows[1]["home_goals"])
        self.assertIsNone(rows[1]["away_goals"])

    def test_text_parser_tracks_date_and_result(self):
        spec = SourceSpec("Nigeria League", "2025-26", "https://example.test/ng.txt", "football_txt")
        raw = """= Nigeria Professional League 2025/2026
# Teams 20
▪ Matchday 1
  Fri Aug 22 2025
           Remo Stars FC              v Rivers United FC           1-1
  Sun Aug 24 2025
           El-Kanemi Warriors FC      v Bendel FC                  2-0
"""
        rows = parse_football_txt(raw, spec)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["match_date"], "2025-08-22")
        self.assertEqual(rows[0]["home_team"], "Remo Stars FC")
        self.assertEqual((rows[1]["home_goals"], rows[1]["away_goals"]), (2, 0))

    def test_text_parser_supports_short_date_and_unplayed_fixture(self):
        spec = SourceSpec("Nigeria League", "2024-25", "https://example.test/ng.txt", "football_txt")
        raw = """▪ Matchday 1
  08.09.
    16:00  Abia Warriors FC           v Remo Stars FC
"""
        rows = parse_football_txt(raw, spec)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["match_date"], "2024-09-08")
        self.assertIsNone(rows[0]["home_goals"])


if __name__ == "__main__":
    unittest.main()
