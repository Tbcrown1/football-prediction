"""Small, deterministic Elo rating update utility."""
def expected_score(rating: float, opponent_rating: float, home_advantage: float = 0.0) -> float:
    return 1.0 / (1.0 + 10.0 ** ((opponent_rating - rating - home_advantage) / 400.0))

def update_rating(rating: float, opponent_rating: float, actual_score: float, k_factor: float = 20.0, home_advantage: float = 0.0) -> float:
    if not 0.0 <= actual_score <= 1.0:
        raise ValueError("actual_score must be between 0 and 1")
    if k_factor <= 0:
        raise ValueError("k_factor must be positive")
    return rating + k_factor * (actual_score - expected_score(rating, opponent_rating, home_advantage))
