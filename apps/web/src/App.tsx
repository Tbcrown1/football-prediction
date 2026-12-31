import { useEffect, useState } from "react";
import { Activity, BarChart3, CalendarDays, ChevronLeft, ChevronRight, ShieldCheck, Target, TrendingUp } from "lucide-react";
import { getForecastsForDate, getForecastPerformance, getSystemStatus, invalidatePublicStatusCache } from "./api";
import type { DataHealth, Forecast, ForecastPerformance, ModelStatus, PublicationStatus } from "./types";

function pct(value: number) { return `${(value * 100).toFixed(1)}%`; }
function metric(value: number | null | undefined) { return value == null ? "—" : value.toFixed(3); }
function nigeriaDateKey(value = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Lagos", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(value);
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return part("year") + "-" + part("month") + "-" + part("day");
}
function shiftDate(dateKey: string, days: number) {
  const value = new Date(dateKey + "T00:00:00Z");
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}
function weekDates(dateKey: string) {
  const value = new Date(dateKey + "T00:00:00Z");
  value.setUTCDate(value.getUTCDate() - value.getUTCDay());
  return Array.from({ length: 7 }, (_, index) => shiftDate(value.toISOString().slice(0, 10), index));
}
function kickoffLabel(value: string | null) {
  if (!value) return "Kickoff time unavailable";
  // Only timestamps that carry a timezone can be converted safely.
  if (/T.*(Z|[+-]\d{2}:?\d{2})$/.test(value)) {
    const time = new Date(value);
    if (!Number.isNaN(time.getTime())) return time.toLocaleTimeString("en-NG", { timeZone: "Africa/Lagos", hour: "2-digit", minute: "2-digit" }) + " WAT";
  }
  return value + " (local kickoff)";
}
function pickLabel(f: Forecast) {
  if (f.pick === "home") return f.home + " to win";
  if (f.pick === "away") return f.away + " to win";
  return "Draw";
}
const METHODS = [
  ["GOAL PROBABILITY", "Poisson", "Expected goals from each team's attack and defence in its league, turned into a table of score probabilities."],
  ["LOW-SCORE ADJUSTMENT", "Dixon–Coles", "The Poisson table with a correction for 0–0, 1–0, 0–1 and 1–1 results."],
  ["RECENT FORM WEIGHTED", "Time-decay Dixon–Coles", "Fits team attack and defence with newer matches counting for more, and learns the low-score correction from the data."],
  ["TEAM STRENGTH", "Elo", "Ratings updated after every result, converted into home, draw and away probabilities."],
  ["MARGIN OF VICTORY", "Goal-margin Elo", "Elo ratings that also count how big each win was and ease back towards average between seasons."],
  ["MACHINE LEARNING", "Logistic model", "A statistical classifier trained only on matches played before the one being predicted."],
  ["COMBINATION", "Ensemble", "An average of several of these models. It has to pass the same tests as any single model."],
] as const;
const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

export default function App() {
  const [items, setItems] = useState<Forecast[]>([]);
  const [selectedDate, setSelectedDate] = useState(() => nigeriaDateKey());
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [dataHealth, setDataHealth] = useState<DataHealth | null>(null);
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null);
  const [publicationStatus, setPublicationStatus] = useState<PublicationStatus | null>(null);
  const [performance, setPerformance] = useState<ForecastPerformance | null>(null);

  useEffect(() => {
    let active = true;
    const load = async (refreshStatus = false) => {
      if (refreshStatus) invalidatePublicStatusCache();
      try {
        const [forecasts, status, report] = await Promise.all([getForecastsForDate(selectedDate), getSystemStatus(), getForecastPerformance()]);
        if (!active) return;
        setItems(forecasts); setDataHealth(status.dataHealth); setModelStatus(status.modelStatus);
        setPublicationStatus(status.publication); setPerformance(report); setError(""); setLastUpdated(new Date());
      } catch (e) { if (active) setError(e instanceof Error ? e.message : "Unable to refresh forecasts."); }
      finally { if (active) setLoading(false); }
    };
    setItems([]); setError(""); setLoading(true); void load();
    const timer = window.setInterval(() => { void load(true); }, 5 * 60 * 1000);
    return () => { active = false; window.clearInterval(timer); };
  }, [selectedDate]);

  return <main className="shell">
    <header className="topbar">
      <a className="brand" href="#"><span className="brand-mark"><Activity size={20}/></span> FPE<span className="brand-muted"> / ENGINE</span></a>
      <nav><a className="active" href="#today">Today</a><a href="#method">Methodology</a><a href="#performance">Results archive</a></nav>
      <span className="live-pill"><i/> AUTONOMOUS MODEL</span>
    </header>

    <section className="hero">
      <div className="eyebrow"><span/> INDEPENDENT FOOTBALL INTELLIGENCE</div>
      <h1>Read the game.<br/><em>Model the outcome.</em></h1>
      <p className="hero-copy">Evidence-led match forecasts built from football data, statistical models and transparent performance tracking — not copied prediction feeds.</p>
      <div className="hero-meta"><span><CalendarDays size={15}/> WEEKLY MATCH DAYS</span><span><ShieldCheck size={15}/> MODEL-LED</span><span><Activity size={15}/> 3-HOUR DATA CYCLE</span><span><Target size={15}/> UP TO 10 MATCHES</span></div>
    </section>

    <section className="system-strip" aria-label="Autonomous system status">
      <div><span>DATA SOURCES</span><strong>{dataHealth ? `${dataHealth.fresh_source_count}/${dataHealth.source_count}` : "—"}</strong><small>fresh within 72 hours</small></div>
      <div><span>MODEL VALIDATION</span><strong>{modelStatus?.promoted_model ?? "Not promoted"}</strong><small>{modelStatus?.evaluated ? `${modelStatus.completed_matches ?? 0} completed matches evaluated` : "Awaiting first evaluation"}</small></div>
      <div><span>TODAY'S PUBLISHED</span><strong>{publicationStatus?.published_count ?? 0} / 10</strong><small>{publicationStatus?.forecast_date ?? "Awaiting status"} · {publicationStatus?.model ?? "No published model"}</small></div>
    </section>

    <section className="day-picker" aria-label="Choose match day">
      <div className="week-navigation">
        <button type="button" aria-label="Previous week" onClick={() => setSelectedDate((current) => shiftDate(current, -7))}><ChevronLeft size={17}/></button>
        <span>{new Date(weekDates(selectedDate)[0] + "T12:00:00Z").toLocaleDateString("en-NG", { month: "long", year: "numeric", timeZone: "Africa/Lagos" })}</span>
        <button type="button" aria-label="Next week" onClick={() => setSelectedDate((current) => shiftDate(current, 7))}><ChevronRight size={17}/></button>
      </div>
      <div className="weekday-list">
        {weekDates(selectedDate).map((day, index) => (
          <button key={day} type="button" className={selectedDate === day ? "weekday active" : "weekday"} aria-pressed={selectedDate === day} onClick={() => setSelectedDate(day)}>
            <span>{WEEKDAYS[index].slice(0, 3)}</span><strong>{Number(day.slice(-2))}</strong>
            <small>{new Date(day + "T12:00:00Z").toLocaleDateString("en-NG", { month: "short", timeZone: "Africa/Lagos" })}</small>
          </button>
        ))}
      </div>
    </section>
    <section className="section-head" id="today">
      <div><div className="eyebrow">THE DAILY BOARD</div><h2>{WEEKDAYS[new Date(selectedDate + "T12:00:00Z").getUTCDay()]}, {new Date(selectedDate + "T12:00:00Z").toLocaleDateString("en-NG", { day: "numeric", month: "long", year: "numeric", timeZone: "Africa/Lagos" })}</h2><p>Up to 10 highest-confidence forecasts for this date, strongest first. Predictions are estimates, not certainties.</p></div>
      <div className="count"><strong>{items.length}</strong><span> MATCHES</span></div>
    </section>
    <p className="refresh-note">{lastUpdated ? "Board checked " + lastUpdated.toLocaleTimeString("en-NG", { timeZone: "Africa/Lagos", hour: "2-digit", minute: "2-digit" }) + " WAT · automatically checks for updates every 5 minutes" : "Connecting to the live forecast board…"}</p>

    {loading && <div className="notice">Connecting to forecast service…</div>}
    {error && <div className="notice warning">{error}. Please try again shortly.</div>}
    {!loading && !error && items.length === 0 && <div className="empty"><Target size={26}/><h3>No forecasts published yet</h3><p>No forecasts have been published for fixtures on {selectedDate}. New forecasts appear after they pass the publication checks; the system never invents matches.</p></div>}

    <section className="forecast-list">
      {items.map((f, index) => <article className="match-card" key={f.id}>
        <div className="match-index">{String(index + 1).padStart(2, "0")}</div>
        <div className="match-main"><div className="match-meta">{f.competition} <span>·</span> {new Date(`${f.matchDate}T12:00:00`).toLocaleDateString()} <span>·</span> {kickoffLabel(f.kickoff)}</div><div className="teams"><strong>{f.home}</strong><span>vs</span><strong>{f.away}</strong></div>
          <div className="match-extra">
            {f.expectedHomeGoals != null && f.expectedAwayGoals != null && <span>Expected goals {f.expectedHomeGoals.toFixed(1)} – {f.expectedAwayGoals.toFixed(1)}</span>}
            {f.bttsYes != null && <span>Both score {pct(f.bttsYes)}</span>}
            {f.over25 != null && <span>Over 2.5 {pct(f.over25)}</span>}
            {f.modelsAgreeing != null && <span>{f.modelsAgreeing}/{f.modelsCompared} models agree</span>}
          </div></div>
        <div className="probabilities"><div><span>HOME</span><b>{pct(f.homeWin)}</b></div><div><span>DRAW</span><b>{pct(f.draw)}</b></div><div><span>AWAY</span><b>{pct(f.awayWin)}</b></div></div>
        <div className="score"><span>TOP SCORELINE</span><strong>{f.mostLikelyScore}</strong><small>{f.scoreProbability == null ? "—" : `${pct(f.scoreProbability)} probability`}</small></div>
        {f.pick && f.confidence != null
          ? <div className={"confidence " + (f.confidenceLabel ?? "low")}><b>{pickLabel(f)}</b>{pct(f.confidence)} · {f.confidenceLabel} confidence</div>
          : <div className="confidence">{f.model.replaceAll("_", " ")} model</div>}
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
        <div><span>PERFORMANCE STATUS</span><strong>Measured separately</strong><small>settled results only; not a publishing switch</small></div>
      </div>
      <div className="performance-table">
        <table>
          <thead><tr><th>MODEL</th><th>FIXTURES</th><th>BRIER ↓</th><th>LOG LOSS ↓</th><th>OUTCOME ACC.</th><th>EXACT SCORE</th></tr></thead>
          <tbody>{Object.entries(performance.matched_sample?.models ?? {}).map(([name, model]) => <tr key={name}>
            <td>{name.replaceAll("_", " ")}</td><td>{model.evaluated_matches}</td><td>{metric(model.brier_score)}</td><td>{metric(model.log_loss)}</td><td>{model.outcome_accuracy == null ? "—" : pct(model.outcome_accuracy)}</td><td>{model.exact_score_hit_rate == null ? "N/A" : pct(model.exact_score_hit_rate)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <p className="notice">{performance.sample_size_warning ?? "Small samples should not be treated as proof of model superiority."}</p>
    </>}

    <section className="section-head" id="method">
      <div>
        <div className="eyebrow">HOW THE ENGINE WORKS</div>
        <h2>Independent models, tested before use</h2>
        <p>Each method is back-tested on the same matches in date order. Only the one that passes the checks with the lowest error on recent matches publishes forecasts.</p>
      </div>
    </section>
    <section className="method-grid" aria-label="Prediction methodology">
      {METHODS.map(([tag, title, body], index) => <article key={title}>
        <span>{String(index + 1).padStart(2, "0")} · {tag}</span>
        <h3>{title}</h3>
        <p>{body}</p>
      </article>)}
      <article className="method-governance">
        <span>EVIDENCE BEFORE PUBLISHING</span>
        <h3>Chronological evaluation</h3>
        <p>Historical fixtures are tested in date order. For each target match, only completed results strictly before its date may be used; matches on the same date are excluded to prevent future-information leakage.</p>
        <small>Promotion requires at least 300 evaluated matches in both rolling evaluation and a separate later-date holdout, plus at least a 1% Brier-score improvement over the matched baseline in both. The model must pass separate chronological rolling and holdout gates; each fixture then passes freshness, date, probability and integrity checks before publication.</small>
      </article>
    </section>

    <section className="metrics" aria-label="Model principles">
      <div><BarChart3/><span>MODEL CANDIDATES</span><strong>{METHODS.length} methods</strong><small>Compared on the same historical matches</small></div>
      <div><TrendingUp/><span>PERFORMANCE</span><strong>{modelStatus?.evaluated ? "Evaluation recorded" : "Awaiting evaluation"}</strong><small>No unverified accuracy claims</small></div>
      <div><ShieldCheck/><span>INTEGRITY</span><strong>Independent inputs</strong><small>Fixtures and results, not rival tips</small></div>
    </section>
    <footer>
      <span>FOOTBALL PREDICTION ENGINE</span>
      <span>18+ only · Forecasts are estimates, not betting advice · No guaranteed outcomes · If you bet, only risk what you can afford to lose</span>
      <span>No accounts or sign-in. Our hosting providers may log standard request data such as IP address.</span>
      {dataHealth?.sources?.some((source) => source.source_url.includes("football-data.org")) && <span>Football data provided by the Football-Data.org API</span>}
    </footer>
  </main>;
}
