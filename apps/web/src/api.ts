/// <reference types="vite/client" />
import type {
  DataHealth, Forecast, ForecastPerformance, HighConfidenceBoard,
  ModelStatus, PublicationStatus,
} from "./types";

const API = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API}${path}`, { method: "GET" });
  if (!response.ok) throw new Error(`Service request failed: ${path}`);
  return response.json() as Promise<T>;
}

type PublicStatus = {
  dataHealth: DataHealth;
  modelStatus: ModelStatus;
  performance: ForecastPerformance;
  publication: PublicationStatus;
};

let publicStatusRequest: Promise<PublicStatus> | null = null;

function getPublicStatus(): Promise<PublicStatus> {
  if (!publicStatusRequest) {
    publicStatusRequest = getJson<PublicStatus>("/api/v1/public/status").catch((error) => {
      publicStatusRequest = null;
      throw error;
    });
  }
  return publicStatusRequest;
}

function mapForecasts(items: Array<Record<string, any>>): Forecast[] {
  return (items ?? []).map((item) => {
    const forecast = item.forecast ?? {};
    return {
      id: item.forecast_id ?? item.match_id,
      matchDate: item.match_date,
      kickoff: item.kickoff_time ?? null,
      competition: item.competition ?? "Competition unavailable",
      model: item.model ?? "promoted model",
      home: item.home_team ?? "Home team",
      away: item.away_team ?? "Away team",
      homeWin: forecast.home_win,
      draw: forecast.draw,
      awayWin: forecast.away_win,
      expectedHomeGoals: null,
      expectedAwayGoals: null,
      mostLikelyScore: forecast.most_likely_score ?? "—",
      scoreProbability: forecast.score_probability ?? null,
      confidence: "low" as const,
      status: "published" as const,
    };
  });
}

export async function getForecastsForDate(matchDate: string): Promise<Forecast[]> {
  const payload = await getJson<{ items: Array<Record<string, any>> }>(
    "/api/v1/forecasts/by-date?match_date=" + encodeURIComponent(matchDate)
  );
  return mapForecasts(payload.items ?? []);
}

export function invalidatePublicStatusCache(): void {
  publicStatusRequest = null;
}

export async function getSystemStatus(): Promise<{
  dataHealth: DataHealth;
  modelStatus: ModelStatus;
  publication: PublicationStatus;
}> {
  const status = await getPublicStatus();
  return { dataHealth: status.dataHealth, modelStatus: status.modelStatus, publication: status.publication };
}

export async function getForecastPerformance(): Promise<ForecastPerformance> {
  const status = await getPublicStatus();
  return status.performance;
}

export async function getHighConfidenceForDate(matchDate: string): Promise<HighConfidenceBoard> {
  return getJson<HighConfidenceBoard>(
    "/api/v1/high-confidence/by-date?match_date=" + encodeURIComponent(matchDate)
  );
}
