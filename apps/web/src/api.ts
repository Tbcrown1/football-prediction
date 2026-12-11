/// <reference types="vite/client" />
import type { Forecast } from "./types";

const API = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export async function getForecasts(): Promise<Forecast[]> {
  const response = await fetch(`${API}/api/v1/forecasts/today`);
  if (!response.ok) throw new Error("Forecast service is unavailable");
  const payload = await response.json();
  return payload.items as Forecast[];
}