import { useEffect, useState } from "react";
import { Activity, BarChart3, CalendarDays, ShieldCheck, Target, TrendingUp } from "lucide-react";
import { getForecasts, getForecastPerformance, getSystemStatus } from "./api";
import type { DataHealth, Forecast, ForecastPerformance, ModelStatus } from "./types";

function pct(value: number) { return `${(value * 100).toFixed(1)}%`; }
function metric(value: number | null | undefined) { return value == null ? "—" : value.toFixed(3); }

export default function App() {
  const [items, setItems] = useState<Forecast[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [dataHealth, setDataHealth] = useState<DataHealth | null>(null);
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null);
  const [performance, setPerformance] = useState<ForecastPerformance | null>(null);

  useEffect(() => {
    Promise.all([getForecasts(), getSystemStatus(), getForecastPerformance()])
      .then(([forecasts, status, report]) => {
        setItems(forecasts);
        setDataHealth(status.dataHealth);
        setModelStatus(status.modelStatus);
        setPerformance(report);
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  return <main className="shell">
    <header className="topbar">
      <a className="brand" href="#"><span className="brand-mark"><Activity size={20}/></span> FPE<span className="brand-muted"> / ENGINE</span></a>
      <nav><a className="active" href="#today">Today</a><a href="#method">Methodology</a><a href="#history">Results archive</a></nav>
      <span className="live-pill"><i/> AUTONOMOUS MODEL</span>
    </header>

    <section className="hero">
      <div className="eyebrow"><span/> INDEPENDENT FOOTBALL INTELLIGENCE</div>
      <h1>Read the game.<br/><em>Model the outcome.</em></h1>
      <p className="hero-copy">Evidence-led match forecasts built from football data, statistical models and transparent performance tracking — not copied prediction feeds.</p>
      <div className="hero-meta"><span><CalendarDays size={15}/> DAILY FORECASTS</span><span><ShieldCheck size={15}/> MODEL-LED</span><span><Target size={15}/> UP TO 10 MATCHES</span></div>
    </section>

    <section className="system-strip" aria-label="Autonomous system status">
      <div><span>DATA SOURCES</span><strong>{dataHealth ? `${dataHealth.fresh_source_count}/${dataHealth.source_count}` : "—"}</strong><small>fresh within 72 hours</small></div>
      <div><span>MODEL VALIDATION</span><strong>{modelStatus?.promoted_model ?? "Not promoted"}</strong><small>{modelStatus?.evaluated ? `${modelStatus.completed_matches ?? 0} completed matches evaluated` : "Awaiting first evaluation"}</small></div>
      <div><span>PUBLISHING</span><strong>{modelStatus?.publishing_enabled ? "Enabled" : "Disabled"}</strong><small>only enabled after validation gates</small></div>
    </section>

    <section className="section-head" id="today">
      <div><div className="eyebrow">THE DAILY BOARD</div><h2>Today's selected fixtures</h2><p>Ranked by model suitability. Scorelines are probability estimates, not certainties.</p></div>
      <div className="count"><strong>{items.length || "—"}</strong><span> / 10 PICKS</span></div>
    </section>

    {loading && <div className="notice">Connecting to forecast service…</div>}
    {error && <div className="notice warning">{error}. Start the API to load published forecasts.</div>}
    {!loading && !error && items.length === 0 && <div className="empty"><Target size={26}/><h3>No forecasts published yet</h3><p>The daily board will populate only after fresh fixture data is available and a model passes chronological evaluation gates.</p></div>}

    <section className="forecast-list">
      {items.slice(0, 10).map((f, index) => <article className="match-card" key={f.id}>
        <div className="match-index">{String(index + 1).padStart(2, "0")}</div>
        <div className="match-main"><div className="match-meta">{f.competition} <span>·</span> {new Date(f.kickoff).toLocaleString()}</div><div className="teams"><strong>{f.home}</strong><span>vs</span><strong>{f.away}</strong></div></div>
        <div className="probabilities"><div><span>HOME</span><b>{pct(f.homeWin)}</b></div><div><span>DRAW</span><b>{pct(f.draw)}</b></div><div><span>AWAY</span><b>{pct(f.awayWin)}</b></div></div>
        <div className="score"><span>TOP SCORELINE</span><strong>{f.mostLikelyScore}</strong><small>{pct(f.scoreProbability)} probability</small></div>
        <div className={`confidence ${f.confidence}`}>{f.confidence} confidence</div>
      </article>)}
    </section>

    <section className="section-head" id="performance">
      <div><div className="eyebrow">TRANSPARENT TRACK RECORD</div><h2>Archived forecast performance</h2><p>Scores are calculated only after archived forecasts have matching final results. They are not claims of future accuracy.</p></div>
    </section>
    {!performance?.evaluated && <div className="empty"><BarChart3 size={26}/><h3>Performance evidence not available yet</h3><p>{performance?.reason ?? "No settled candidate forecasts have been evaluated. The system will show results when factual final scores are available."}</p></div>}
    {performance?.evaluated && <>
      <div className="system-strip">
        <div><span>SETTLED SNAPSHOTS</span><strong>{performance.settled_forecast_count ?? 0}</strong><small>archived forecasts with final results</small></div>
        <div><span>FOUR-MODEL MATCHED SAMPLE</span><strong>{performance.matched_sample?.evaluated_forecast_count ?? 0}</strong><small>fixtures containing all valid model probabilities</small></div>
        <div><span>MODEL PUBLISHING</span><strong>Disabled</strong><small>evaluation does not authorize publishing</small></div>
      </div>
      <div className="performance-table">
        <table>
          <thead><tr><th>MODEL</th><th>FIXTURES</th><th>BRIER ↓</th><th>LOG LOSS ↓</th><th>OUTCOME ACC.</th><th>EXACT SCORE</th></tr></thead>
          <tbody>{Object.entries(performance.matched_sample?.models ?? {}).map(([name, model]) => <tr key={name}>
            <td>{name.replace("_", " ")}</td><td>{model.evaluated_matches}</td><td>{metric(model.brier_score)}</td><td>{metric(model.log_loss)}</td><td>{model.outcome_accuracy == null ? "—" : pct(model.outcome_accuracy)}</td><td>{model.exact_score_hit_rate == null ? "N/A" : pct(model.exact_score_hit_rate)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <p className="notice">{performance.sample_size_warning ?? "Small samples should not be treated as proof of model superiority."}</p>
    </>}
    <section className="metrics" id="method">
      <div><BarChart3/><span>MODEL CANDIDATES</span><strong>Poisson · Dixon–Coles · Elo · ML</strong><small>Compared independently; no arbitrary blend</small></div>
      <div><TrendingUp/><span>PERFORMANCE</span><strong>{modelStatus?.evaluated ? "Evaluation recorded" : "Awaiting evaluation"}</strong><small>No unverified accuracy claims</small></div>
      <div><ShieldCheck/><span>INTEGRITY</span><strong>Independent inputs</strong><small>Fixtures and results, not rival tips</small></div>
    </section>
    <footer id="history"><span>FOOTBALL PREDICTION ENGINE</span><span>Forecasts are estimates · No guaranteed outcomes</span></footer>
  </main>;
}