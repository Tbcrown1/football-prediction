export type Forecast = {
  id: string;
  matchDate: string;
  kickoff: string | null;
  competition: string;
  model: string;
  home: string;
  away: string;
  homeWin: number;
  draw: number;
  awayWin: number;
  expectedHomeGoals: number | null;
  expectedAwayGoals: number | null;
  mostLikelyScore: string;
  scoreProbability: number | null;
  confidence: "low" | "medium" | "high";
  status: "scheduled" | "published" | "settled";
};

export type DataHealth = {
  source_count: number;
  fresh_source_count: number;
  sources?: Array<{
    source_url: string;
    fetched_at: string | null;
    row_count: number;
    status: string;
    age_hours: number | null;
    fresh: boolean;
  }>;
};

export type ModelStatus = {
  evaluated: boolean;
  evaluated_at?: string | null;
  completed_matches?: number;
  promoted_model?: string | null;
  governance?: {
    eligible: boolean;
    reason: string;
  };
};

export type ForecastPerformance = {
  evaluated: boolean;
  reason?: string;
  settled_forecast_count?: number;
  matched_fixture_count_all_families?: number;
  models?: Record<string, {
    evaluated_matches: number;
    brier_score: number | null;
    log_loss: number | null;
    outcome_accuracy: number | null;
    exact_score_hit_rate: number | null;
  }>;
  matched_sample?: {
    evaluated_forecast_count: number;
    models: Record<string, {
      evaluated_matches: number;
      brier_score: number | null;
      log_loss: number | null;
      outcome_accuracy: number | null;
      exact_score_hit_rate: number | null;
    }>;
  };
  sample_size_warning?: string;
};

export type PublicationStatus = {
  published: boolean;
  published_count: number;
  forecast_date: string;
  model: string | null;
};

export type HighConfidencePrediction = {
  publication_id: string;
  match_id: string;
  forecast_date: string;
  match_date: string;
  kickoff_time: string | null;
  competition: string;
  home_team: string;
  away_team: string;
  selection: "home_win" | "draw" | "away_win";
  probability: number;
  supporting_models: string[];
  published_at: string;
  settlement_status: "pending" | "correct" | "incorrect";
  actual_home_goals: number | null;
  actual_away_goals: number | null;
  settled_at: string | null;
};

export type HighConfidenceBoard = {
  date: string;
  enabled: boolean;
  items: HighConfidencePrediction[];
  published?: boolean;
  message?: string | null;
};
