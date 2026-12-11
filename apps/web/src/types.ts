export type Forecast = {
  id: string;
  kickoff: string;
  competition: string;
  home: string;
  away: string;
  homeWin: number;
  draw: number;
  awayWin: number;
  expectedHomeGoals: number;
  expectedAwayGoals: number;
  mostLikelyScore: string;
  scoreProbability: number;
  confidence: "low" | "medium" | "high";
  status: "scheduled" | "published" | "settled";
};

export type DataHealth = {
  source_count: number;
  fresh_source_count: number;
  sources: Array<{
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
  publishing_enabled: boolean;
  governance?: {
    eligible: boolean;
    reason: string;
  };
};
