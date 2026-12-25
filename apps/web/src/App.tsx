import { useEffect, useState } from "react";
import { Activity, BarChart3, CalendarDays, ChevronLeft, ChevronRight, ShieldCheck, Target, TrendingUp } from "lucide-react";
import { getForecastsForDate, getForecastPerformance, getSystemStatus, invalidatePublicStatusCache } from "./api";
import HighConfidencePage from "./HighConfidencePage";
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
  const [activePage, setActivePage] = useState<"main" | "high-confidence">(
    () => window.location.hash === "#high-confidence" ? "high-confidence" : "main"
  );

  useEffect(() => {
    const syncPage = () => {
      setActivePage(window.location.hash === "#high-confidence" ? "high-confidence" : "main");
    };
    window.addEventListener("hashchange", syncPage);
    return () => window.removeEventListener("hashchange", syncPage);
  }, []);

  useEffect(() => {
    if (activePage !== "main") return;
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
    setLoading(true); void load();
    const timer = window.setInterval(() => { void load(true); }, 5 * 60 * 1000);
    return () => { active = false; window.clearInterval(timer); };
  }, [selectedDate, activePage]);

  if (activePage === "high-confidence") return <HighConfidencePage />;

  return <main className="shell">
    <header className="topbar">
      <a className="brand" href="#"><span className="brand-mark"><Activity size={20}/></span> FPE<span className="brand-muted"> / ENGINE</span></a>
      <nav><a className="active" href="#today">Today</a><a href="#method">Methodology</a><a href="#history">Results archive</a><a href="#high-confidence">High confidence</a></nav>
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
      <div><div className="eyebrow">THE DAILY BOARD</div><h2>{WEEKDAYS[new Date(selectedDate + "T12:00:00Z").getUTCDay()]}, {new Date(selectedDate + "T12:00:00Z").toLocaleDateString("en-NG", { day: "numeric", month: "long", year: "numeric", timeZone: "Africa/Lagos" })}</h2><p>Published forecasts for fixtures scheduled on this date. Predictions are estimates, not certainties.</p></div>
      <div className="count"><strong>{items.length}</strong><span> MATCHES</span></div>
    </section>
    <p className="refresh-note">{lastUpdated ? "Board checked " + lastUpdated.toLocaleTimeString("en-NG", { timeZone: "Africa/Lagos", hour: "2-digit", minute: "2-digit" }) + " WAT · automatically checks for updates every 5 minutes" : "Connecting to the live forecast board…"}</p>

    {loading && <div className="notice">Connecting to forecast service…</div>}
    {error && <div className="notice warning">{error}. Please try again shortly.</div>}
    {!loading && !error && items.length === 0 && <div className="empty"><Target size={26}/><h3>No forecasts published yet</h3><p>No forecasts have been published for fixtures on {selectedDate}. New forecasts appear after they pass the publication checks; the system never invents matches.</p></div>}

    <section className="forecast-list">
      {items.map((f, index) => <article className="match-card" key={f.id}>
        <div className="match-index">{String(index + 1).padStart(2, "0")}</div>
        <div className="match-main"><div className="match-meta">{f.competition} <span>·</span> {new Date(`${f.matchDate}T12:00:00`).toLocaleDateString()} <span>·</span> {f.kickoff ? f.kickoff : "Kickoff time unavailable"}</div><div className="teams"><strong>{f.home}</strong><span>vs</span><strong>{f.away}</strong></div></div>
        <div className="probabilities"><div><span>HOME</span><b>{pct(f.homeWin)}</b></div><div><span>DRAW</span><b>{pct(f.draw)}</b></div><div><span>AWAY</span><b>{pct(f.awayWin)}</b></div></div>
        <div className="score"><span>TOP SCORELINE</span><strong>{f.mostLikelyScore}</strong><small>{f.scoreProbability == null ? "—" : `${pct(f.scoreProbability)} probability`}</small></div>
        <div className="confidence low">{f.model} model</div>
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
            <td>{name.replace("_", " ")}</td><td>{model.evaluated_matches}</td><td>{metric(model.brier_score)}</td><td>{metric(model.log_loss)}</td><td>{model.outcome_accuracy == null ? "—" : pct(model.outcome_accuracy)}</td><td>{model.exact_score_hit_rate == null ? "N/A" : pct(model.exact_score_hit_rate)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <p className="notice">{performance.sample_size_warning ?? "Small samples should not be treated as proof of model superiority."}</p>
    </>}

    <section className="section-head" id="method">
      <div>
        <div className="eyebrow">HOW THE ENGINE WORKS</div>
        <h2>Four independent prediction models</h2>
        <p>Each model produces its own estimate from factual match history. The candidates are compared independently; they are not blended into an unvalidated consensus.</p>
      </div>
    </section>
    <section className="method-grid" aria-label="Prediction methodology">
      <article>
        <span>01 · GOAL PROBABILITY</span>
        <h3>Poisson model</h3>
        <p>Estimates each team's expected goals using earlier completed matches in the same competition. Home attack, home defence, away attack and away defence are compared with league scoring averages, with shrinkage toward those averages when samples are limited.</p>
        <small>The expected goal rates are converted into a score-probability matrix. The matrix supplies 1X2, both-teams-to-score, over-2.5 and most-likely-score estimates.</small>
      </article>
      <article>
        <span>02 · LOW-SCORE ADJUSTMENT</span>
        <h3>Dixon–Coles model</h3>
        <p>Starts from the Poisson score matrix and applies a correction to the low-score outcomes, particularly 0–0, 1–0, 0–1 and 1–1. This is intended to account for dependence that a basic independent-goals model can miss.</p>
        <small>The corrected matrix is then used to calculate the same match-market probabilities and scoreline estimates.</small>
      </article>
      <article>
        <span>03 · TEAM STRENGTH</span>
        <h3>Elo model</h3>
        <p>Uses team-strength ratings updated from completed match results. The rating difference, together with the model's home-advantage treatment, is converted into estimated home-win, draw and away-win probabilities.</p>
        <small>Elo provides an outcome-probability perspective separate from the goal-score distribution models.</small>
      </article>
      <article>
        <span>04 · MACHINE LEARNING</span>
        <h3>ML Logistic model</h3>
        <p>Fits a multinomial logistic model to historical match features, including team form and scoring/conceding information. It estimates the probabilities of a home win, draw or away win.</p>
        <small>Training data must precede the fixture being evaluated. The model is treated as a candidate, not assumed to be more accurate because it uses machine learning.</small>
      </article>
      <article className="method-governance">
        <span>05 · EVIDENCE BEFORE PUBLISHING</span>
        <h3>Chronological evaluation</h3>
        <p>Historical fixtures are tested in date order. For each target match, only completed results strictly before its date may be used; matches on the same date are excluded to prevent future-information leakage.</p>
        <small>Promotion requires at least 300 evaluated matches in both rolling evaluation and a separate later-date holdout, plus at least a 1% Brier-score improvement over the matched baseline in both. The model must pass separate chronological rolling and holdout gates; each fixture then passes freshness, date, probability and integrity checks before publication.</small>
      </article>
    </section>

    <section className="metrics" aria-label="Model principles">
      <div><BarChart3/><span>MODEL CANDIDATES</span><strong>Poisson · Dixon–Coles · Elo · ML</strong><small>Compared independently; no arbitrary blend</small></div>
      <div><TrendingUp/><span>PERFORMANCE</span><strong>{modelStatus?.evaluated ? "Evaluation recorded" : "Awaiting evaluation"}</strong><small>No unverified accuracy claims</small></div>
      <div><ShieldCheck/><span>INTEGRITY</span><strong>Independent inputs</strong><small>Fixtures and results, not rival tips</small></div>
    </section>
    <footer id="history"><span>FOOTBALL PREDICTION ENGINE</span><span>Forecasts are estimates · No guaranteed outcomes</span></footer>
  </main>;
}
