import unittest
from app.models.poisson import poisson_probability, score_matrix, summarize_market_probabilities, most_likely_score
from app.models.dixon_coles import correction, apply_correction
from app.models.elo import expected_score, update_rating

class ForecastModelTests(unittest.TestCase):
    def test_poisson_zero_rate(self):
        self.assertEqual(poisson_probability(0, 0), 1)
        self.assertEqual(poisson_probability(1, 0), 0)

    def test_score_matrix_and_markets(self):
        matrix = score_matrix(1.4, 1.0)
        self.assertEqual(len(matrix), 81)
        self.assertAlmostEqual(sum(r["probability"] for r in matrix), 0.999, places=2)
        markets = summarize_market_probabilities(matrix)
        self.assertAlmostEqual(markets["home_win"] + markets["draw"] + markets["away_win"], 1.0, places=2)
        self.assertGreaterEqual(most_likely_score(matrix)["probability"], 0)

    def test_dixon_coles_adjustment_normalizes(self):
        matrix = apply_correction(score_matrix(1.3, 0.9), 1.3, 0.9, -0.08)
        self.assertAlmostEqual(sum(r["probability"] for r in matrix), 1.0)
        self.assertGreater(correction(0, 0, 1.3, 0.9, -0.08), 0)

    def test_elo_expected_score_is_symmetric(self):
        self.assertAlmostEqual(expected_score(1500, 1500), 0.5)
        self.assertGreater(update_rating(1500, 1500, 1), 1500)

if __name__ == "__main__":
    unittest.main()
