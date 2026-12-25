import { useEffect, useState } from "react";
import { Activity, ArrowLeft, CalendarDays, CheckCircle2, Clock3, RefreshCw, ShieldCheck, Target, XCircle } from "lucide-react";
import "./independent.css";

const API = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

type Agreement = {
  publication_id: string;
  competition: string;
  home_team: string;
  away_team: string;
  kickoff_time?: string;
  agreed_score: string;
  providers?: Array<{ provider_id: string; predicted_score: string; source_url?: string; attribution_url?: string }>;
  settlement_status?: string;
  actual_score?: string | null;
};
type HighConfidence = {
  snapshot_id: string;
  competition: string;
  home_team: string;
  away_team: string;
  kickoff_time?: string;
  selection: "home" | "draw" | "away";
  probability: number;
  agreeing_models?: string[];
  settlement_status?: string;
  actual_score?: string | null;
};
type DayBoard = { date: string; agreements: Agreement[]; highConfidence: HighConfidence[] };

function nigeriaDateKey(value = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Lagos", year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(value);
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return part("year") + "-" + part("month") + "-" + part("day");
}
function shiftDate(dateKey: string, days: number) {
  const value = new Date(dateKey + "T12:00:00Z");
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}
function weekendDates(dateKey: string) {
  const day = new Date(dateKey + "T12:00:00Z").getUTCDay();
  const untilSaturday = day === 0 ? -1 : (6 - day + 7) % 7;
  const saturday = shiftDate(dateKey, untilSaturday);
  return [saturday, shiftDate(saturday, 1)];
}
function dateLabel(dateKey: string) {
  return new Date(dateKey + "T12:00:00Z").toLocaleDateString("en-NG", {
    weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "Africa/Lagos",
  });
}
async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(API + path, { method: "GET" });
  if (!response.ok) throw new Error("Independent prediction service is temporarily unavailable.");
  return response.json() as Promise<T>;
}
function settlement(item: { settlement_status?: string; actual_score?: string | null }) {
  const status = (item.settlement_status ?? "pending").toLowerCase();
  if (["exact_hit", "correct", "hit", "settled_correct"].includes(status)) return { label: "Correct", className: "settlement-hit", icon: <CheckCircle2 size={14}/> };
  if (["miss", "incorrect", "settled_incorrect"].includes(status)) return { label: "Incorrect", className: "settlement-miss", icon: <XCircle size={14}/> };
  return { label: "Awaiting result", className: "settlement-pending", icon: <Clock3 size={14}/> };
}
function kickoffLabel(value?: string) {
  if (!value) return "Kickoff time unavailable";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleTimeString("en-NG", { timeZone: "Africa/Lagos", hour: "2-digit", minute: "2-digit" }) + " WAT";
}

export default function IndependentBoards() {
  const [selectedDates, setSelectedDates] = useState<string[]>([nigeriaDateKey()]);
  const [dateInput, setDateInput] = useState(nigeriaDateKey());
  const [boards, setBoards] = useState<DayBoard[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [ageConfirmed, setAgeConfirmed] = useState(false);

  useEffect(() => {
    if (!ageConfirmed) return;
    let active = true;
    const load = async () => {
      try {
        const results = await Promise.all(selectedDates.map(async (date) => {
          const [agreement, highConfidence] = await Promise.all([
            getJson<{ items: Agreement[] }>("/api/v1/independent/agreement/by-date?match_date=" + encodeURIComponent(date)),
            getJson<{ items: HighConfidence[] }>("/api/v1/independent/high-confidence/by-date?match_date=" + encodeURIComponent(date)),
          ]);
          return { date, agreements: agreement.items ?? [], highConfidence: highConfidence.items ?? [] };
        }));
        if (!active) return;
        setBoards(results);
        setError("");
        setLastUpdated(new Date());
      } catch (e) {
        if (active) setError(e instanceof Error ? e.message : "Unable to load independent predictions.");
      } finally {
        if (active) setLoading(false);
      }
    };
    setLoading(true);
    void load();
    const timer = window.setInterval(() => { void load(); }, 5 * 60 * 1000);
    return () => { active = false; window.clearInterval(timer); };
  }, [selectedDates, ageConfirmed]);

  const chooseDates = (dates: string[]) => {
    setSelectedDates(dates);
    setDateInput(dates[0]);
  };
  const allAgreements = boards.reduce((sum, board) => sum + board.agreements.length, 0);
  const allHighConfidence = boards.reduce((sum, board) => sum + board.highConfidence.length, 0);

  if (!ageConfirmed) return <main className="independent-shell age-gate-shell">
    <section className="age-gate-card">
      <div className="independent-eyebrow"><span/> AGE-RESTRICTED PREDICTION CONTENT</div>
      <div className="age-gate-number">18+</div>
      <h1>Adults only.</h1>
      <p>This independent predictions page includes third-party prediction content whose provider terms restrict use to adults aged 18 or older. Predictions are for analysis and entertainment, not betting advice.</p>
      <button type="button" onClick={() => setAgeConfirmed(true)}>I confirm I am 18 or older</button>
      <a href="/">Return to the main predictions page</a>
    </section>
  </main>;

  return <main className="independent-shell">
    <header className="independent-topbar">
      <a className="independent-brand" href="/"><span><Activity size={19}/></span> FPE <small>/ INDEPENDENT BOARDS</small></a>
      <a className="back-link" href="/"><ArrowLeft size={15}/> Main predictions</a>
    </header>

    <section className="independent-hero">
      <div className="independent-eyebrow"><span/> TWO SEPARATE PREDICTION SYSTEMS</div>
      <h1>Independent<br/><em>prediction boards.</em></h1>
      <p>Three-provider exact-score agreements and internally calibrated high-confidence selections. Both run separately from the original forecast engines.</p>
      <div className="independent-meta"><span><CalendarDays size={14}/> DATE-BASED BOARD</span><span><ShieldCheck size={14}/> STRICT PUBLICATION GATES</span><span><RefreshCw size={14}/> 5-MINUTE BOARD REFRESH</span></div>
    </section>

    <section className="independent-controls" aria-label="Choose prediction date">
      <div className="date-control-title"><CalendarDays size={17}/> Choose match date</div>
      <div className="date-control-row">
        <input aria-label="Select match date" type="date" value={dateInput} onChange={(event) => chooseDates(event.target.value ? [event.target.value] : [nigeriaDateKey()])}/>
        <button type="button" onClick={() => chooseDates([nigeriaDateKey()])}>Today</button>
        <button type="button" onClick={() => chooseDates([shiftDate(nigeriaDateKey(), 1)])}>Tomorrow</button>
        <button type="button" onClick={() => chooseDates(weekendDates(nigeriaDateKey()))}>This weekend</button>
      </div>
      <div className="date-range-note">{selectedDates.length === 2 ? "Weekend: " + selectedDates.map((d) => new Date(d + "T12:00:00Z").toLocaleDateString("en-NG", { weekday: "short", day: "numeric", month: "short", timeZone: "Africa/Lagos" })).join(" and ") : dateLabel(selectedDates[0])}</div>
    </section>

    <section className="independent-summary">
      <div><span>THREE-SITE AGREEMENTS</span><strong>{allAgreements}</strong><small>unanimous exact-score publications</small></div>
      <div><span>HIGH-CONFIDENCE PICKS</span><strong>{allHighConfidence}</strong><small>internal model consensus selections</small></div>
      <div><span>BOARD STATUS</span><strong>{loading ? "Loading" : error ? "Unavailable" : "Live read-only"}</strong><small>{lastUpdated ? "Checked " + lastUpdated.toLocaleTimeString("en-NG", { timeZone: "Africa/Lagos", hour: "2-digit", minute: "2-digit" }) + " WAT" : "Waiting for first response"}</small></div>
    </section>

    {error && <div className="independent-notice warning">{error}</div>}
    {loading && <div className="independent-notice">Loading independent prediction boards…</div>}

    {boards.map((board) => <section className="independent-day" key={board.date}>
      <div className="independent-day-title"><div><div className="independent-eyebrow">MATCH DAY</div><h2>{dateLabel(board.date)}</h2></div><span>{board.agreements.length + board.highConfidence.length} selections</span></div>

      <section className="independent-panel agreement-panel">
        <div className="independent-panel-heading">
          <div><span className="panel-index">01</span><div><h3>Three-Site Exact-Score Agreement</h3><p>All three independent providers must predict the same scoreline.</p></div></div>
          <span className="panel-count">{board.agreements.length} matches</span>
        </div>
        {board.agreements.length === 0 ? <div className="independent-empty"><Target size={22}/><strong>No unanimous agreements published</strong><p>Only fixtures with three valid, fresh and identical exact-score predictions will appear here.</p></div> :
          <div className="independent-cards">{board.agreements.map((item) => {
            const result = settlement(item);
            return <article className="independent-match" key={item.publication_id}>
              <div className="independent-match-main"><div className="independent-match-meta">{item.competition} · {kickoffLabel(item.kickoff_time)}</div><div className="independent-teams"><strong>{item.home_team}</strong><span>vs</span><strong>{item.away_team}</strong></div></div>
              <div className="independent-score"><small>AGREED SCORE</small><strong>{item.agreed_score}</strong></div>
              <div className={"settlement " + result.className}>{result.icon}<span>{result.label}</span>{item.actual_score ? <small>FT {item.actual_score}</small> : null}</div>
              <div className="provider-agreement">{(item.providers ?? []).map((provider) => <span key={provider.provider_id}>{provider.attribution_url ? <a href={provider.attribution_url} target="_blank" rel="noreferrer">{provider.provider_id.replaceAll("_", " ")}</a> : provider.provider_id.replaceAll("_", " ")}: <b>{provider.predicted_score}</b></span>)}</div>
            </article>;
          })}</div>
        }
      </section>

      <section className="independent-panel confidence-panel">
        <div className="independent-panel-heading">
          <div><span className="panel-index">02</span><div><h3>Internal High-Confidence Predictions</h3><p>At least three models must agree and pass their own historical calibration checks.</p></div></div>
          <span className="panel-count">{board.highConfidence.length} matches</span>
        </div>
        {board.highConfidence.length === 0 ? <div className="independent-empty"><ShieldCheck size={22}/><strong>No selections passed the confidence gates</strong><p>Predictions are withheld until sufficient settled history proves the relevant model probabilities are calibrated.</p></div> :
          <div className="independent-cards">{board.highConfidence.map((item) => {
            const result = settlement(item);
            return <article className="independent-match" key={item.snapshot_id}>
              <div className="independent-match-main"><div className="independent-match-meta">{item.competition} · {kickoffLabel(item.kickoff_time)}</div><div className="independent-teams"><strong>{item.home_team}</strong><span>vs</span><strong>{item.away_team}</strong></div></div>
              <div className="independent-score"><small>MODEL SELECTION</small><strong>{item.selection.toUpperCase()}</strong><small>{(item.probability * 100).toFixed(1)}% consensus</small></div>
              <div className={"settlement " + result.className}>{result.icon}<span>{result.label}</span>{item.actual_score ? <small>FT {item.actual_score}</small> : null}</div>
              <div className="model-agreement">Models: {(item.agreeing_models ?? []).join(", ") || "—"}</div>
            </article>;
          })}</div>
        }
      </section>
    </section>)}

    <footer className="independent-footer"><span>INDEPENDENT BOARDS · FOOTBALL PREDICTION ENGINE · 18+</span><span>Predictions are estimates, not guarantees or betting advice.</span></footer>
  </main>;
}
