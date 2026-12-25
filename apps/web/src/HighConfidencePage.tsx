import { useEffect, useState } from "react";
import { Activity, ArrowLeft, CalendarDays, CheckCircle2, Clock3, ShieldCheck, XCircle } from "lucide-react";
import { getHighConfidenceForDate } from "./api";
import type { HighConfidenceBoard } from "./types";

const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

function nigeriaDateKey(value = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Lagos", year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(value);
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return part("year") + "-" + part("month") + "-" + part("day");
}

function shiftDate(dateKey: string, days: number) {
  const value = new Date(dateKey + "T00:00:00Z");
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

function weekendDate(dateKey: string) {
  const day = new Date(dateKey + "T00:00:00Z").getUTCDay();
  return shiftDate(dateKey, (6 - day + 7) % 7);
}

function formatDate(dateKey: string) {
  return new Date(dateKey + "T12:00:00Z").toLocaleDateString("en-NG", {
    weekday: "long", day: "numeric", month: "long", year: "numeric",
    timeZone: "Africa/Lagos",
  });
}

function pickLabel(selection: string) {
  if (selection === "home_win") return "Home win";
  if (selection === "away_win") return "Away win";
  return "Draw";
}

export default function HighConfidencePage() {
  const [selectedDate, setSelectedDate] = useState(() => nigeriaDateKey());
  const [board, setBoard] = useState<HighConfidenceBoard | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const result = await getHighConfidenceForDate(selectedDate);
        if (!active) return;
        setBoard(result);
        setError("");
        setLastUpdated(new Date());
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : "Unable to load high-confidence predictions.");
      } finally {
        if (active) setLoading(false);
      }
    };
    setLoading(true);
    void load();
    const timer = window.setInterval(() => { void load(); }, 5 * 60 * 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [selectedDate]);

  return <main className="shell independent-page">
    <header className="topbar">
      <a className="brand" href="#today"><span className="brand-mark"><Activity size={20}/></span> FPE<span className="brand-muted"> / HIGH CONFIDENCE</span></a>
      <nav><a href="#today"><ArrowLeft size={14}/> Core predictions</a></nav>
      <span className="live-pill"><i/> SEPARATE MODEL BOARD</span>
    </header>

    <section className="independent-hero">
      <div className="eyebrow"><span/> INTERNAL MODEL AGREEMENT</div>
      <h1>High-confidence<br/><em>match selections.</em></h1>
      <p>Independent 1X2 selections backed by fresh fixture data, model agreement and chronological rolling plus holdout evidence. This board does not alter the main forecast engine.</p>
      <div className="hero-meta">
        <span><ShieldCheck size={15}/> EVIDENCE-GATED</span>
        <span><CalendarDays size={15}/> DATE-BASED BOARD</span>
        <span><Activity size={15}/> SEPARATE ARCHIVE</span>
      </div>
    </section>

    <section className="independent-date-panel">
      <div className="independent-date-heading">
        <div><div className="eyebrow">FIXTURE CALENDAR</div><h2>{formatDate(selectedDate)}</h2></div>
        <label className="date-input-wrap">
          <span>Select date</span>
          <input type="date" value={selectedDate} onChange={(event) => setSelectedDate(event.target.value)}/>
        </label>
      </div>
      <div className="date-shortcuts">
        <button type="button" onClick={() => setSelectedDate(nigeriaDateKey())}>Today</button>
        <button type="button" onClick={() => setSelectedDate(shiftDate(nigeriaDateKey(), 1))}>Tomorrow</button>
        <button type="button" onClick={() => setSelectedDate(weekendDate(nigeriaDateKey()))}>Saturday</button>
        <button type="button" onClick={() => setSelectedDate(shiftDate(weekendDate(nigeriaDateKey()), 1))}>Sunday</button>
        <button type="button" onClick={() => setSelectedDate(shiftDate(selectedDate, -1))}>Previous day</button>
        <button type="button" onClick={() => setSelectedDate(shiftDate(selectedDate, 1))}>Next day</button>
      </div>
    </section>

    <div className="independent-board-meta">
      <span>{board?.items.length ?? 0} published selections</span>
      <span>{lastUpdated ? "Updated " + lastUpdated.toLocaleTimeString("en-NG", { timeZone: "Africa/Lagos", hour: "2-digit", minute: "2-digit" }) + " WAT · checks every 5 minutes" : "Connecting to prediction service…"}</span>
    </div>

    {loading && <div className="notice">Loading high-confidence selections…</div>}
    {error && <div className="notice warning">{error}</div>}
    {!loading && !error && board?.enabled === false && <div className="empty independent-empty">
      <ShieldCheck size={28}/>
      <h3>High-confidence board is not activated yet</h3>
      <p>The separate selection pipeline is built with conservative evidence gates. Public activation remains disabled until its live performance and release checks are approved. The main prediction board continues operating normally.</p>
    </div>}
    {!loading && !error && board?.enabled && board.items.length === 0 && <div className="empty independent-empty">
      <TargetIcon/>
      <h3>No high-confidence selections for this date</h3>
      <p>No fixture passed all model-agreement, source-freshness and historical-evidence requirements. The board will not lower its standards to fill a quota.</p>
    </div>}

    <section className="high-confidence-list">
      {(board?.items ?? []).map((item) => <article className="high-confidence-card" key={item.publication_id}>
        <div className="high-confidence-match">
          <div className="match-meta">{item.competition} · {item.match_date} · {item.kickoff_time || "Kickoff time unavailable"}</div>
          <div className="teams"><strong>{item.home_team}</strong><span>vs</span><strong>{item.away_team}</strong></div>
          <small>Supporting models: {item.supporting_models.join(", ").replaceAll("_", " ")}</small>
        </div>
        <div className="high-confidence-pick">
          <span>HIGH-CONFIDENCE PICK</span>
          <strong>{pickLabel(item.selection)}</strong>
          <small>{(item.probability * 100).toFixed(1)}% model probability</small>
        </div>
        <div className={"settlement-indicator " + item.settlement_status}>
          {item.settlement_status === "correct" ? <CheckCircle2 size={17}/> :
            item.settlement_status === "incorrect" ? <XCircle size={17}/> : <Clock3 size={17}/>}
          <span>{item.settlement_status === "correct" ? "Correct" :
            item.settlement_status === "incorrect" ? "Incorrect" : "Pending"}</span>
          {item.settlement_status !== "pending" && <small>{item.actual_home_goals}–{item.actual_away_goals}</small>}
        </div>
      </article>)}
    </section>

    <p className="independent-disclaimer">This first high-confidence release covers 1X2 outcomes only. It does not label correct-score, BTTS or goals markets as high confidence. Probabilities are estimates, not guarantees.</p>
  </main>;
}

function TargetIcon() {
  return <Activity size={28}/>;
}
