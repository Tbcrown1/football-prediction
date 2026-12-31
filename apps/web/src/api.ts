/// <reference types="vite/client" />
import type { DataHealth, Forecast, ForecastPerformance, ModelStatus, PublicationStatus } from "./types";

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
      expectedHomeGoals: forecast.expected_home_goals ?? null,
      expectedAwayGoals: forecast.expected_away_goals ?? null,
      bttsYes: forecast.btts_yes ?? null,
      over25: forecast.over_2_5 ?? null,
      mostLikelyScore: forecast.most_likely_score ?? "—",
      scoreProbability: forecast.score_probability ?? null,
      pick: item.pick ?? null,
      confidence: item.confidence ?? null,
      confidenceLabel: item.confidence_label ?? null,
      modelsAgreeing: item.models_agreeing ?? null,
      modelsCompared: item.models_compared ?? null,
      dataSource: item.data_source ?? null,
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
