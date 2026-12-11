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