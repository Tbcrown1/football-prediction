/// <reference types="vite/client" />
import type { DataHealth, Forecast, ForecastPerformance, ModelStatus } from "./types";

const API = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API}${path}`);
  if (!response.ok) throw new Error(`Service request failed: ${path}`);
  return response.json() as Promise<T>;
}

export async function getForecasts(): Promise<Forecast[]> {
  const payload = await getJson<{ items: Forecast[] }>("/api/v1/forecasts/today");
  return payload.items ?? [];
}

export async function getSystemStatus(): Promise<{
  dataHealth: DataHealth;
  modelStatus: ModelStatus;
}> {
  const [dataHealth, modelStatus] = await Promise.all([
    getJson<DataHealth>("/api/v1/system/data-health"),
    getJson<ModelStatus>("/api/v1/system/model-status"),
  ]);
  return { dataHealth, modelStatus };
}

export async function getForecastPerformance(): Promise<ForecastPerformance> {
  return getJson<ForecastPerformance>("/api/v1/system/forecast-performance");
}
