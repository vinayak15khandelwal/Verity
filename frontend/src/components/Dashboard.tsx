import { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { Role, Stats, User } from "../lib/types";

const pct = (n: number | null) => (n === null ? "—" : `${Math.round(n * 100)}%`);
const REASONS: Record<string, string> = { user_requested: "Asked for a human", frustration: "Frustration detected", repeated_unanswered: "Repeated unanswered" };

function Card({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="card">
      <div className="card__value">{value}</div>
      <div className="card__label">{label}</div>
      {hint && <div className="card__hint muted">{hint}</div>}
    </div>
  );
}

function BarList({ data, labels }: { data: Record<string, number>; labels?: Record<string, string> }) {
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...entries.map(([, v]) => v));
  if (!entries.length) return <p className="muted">No data yet.</p>;
  return (
    <ul className="barlist">
      {entries.map(([k, v]) => (
        <li key={k}>
          <span className="barlist__label">{labels?.[k] ?? k}</span>
          <span className="barlist__track"><span className="barlist__fill" style={{ width: `${(v / max) * 100}%` }} /></span>
          <span className="barlist__n">{v}</span>
        </li>
      ))}
    </ul>
  );
}

export default function Dashboard() {
  const { user: me } = useAuth();
  const [stats, setStats] = useState<Stats | null>(null);
  const [users, setUsers] = useState<User[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [s, u] = await Promise.all([api.stats(), api.users()]);
      setStats(s); setUsers(u); setError(null);
    } catch (e) { setError((e as Error).message); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const patch = async (u: User, change: { role?: Role; is_active?: boolean }) => {
    try { await api.updateUser(u.id, change); await load(); } catch (e) { setError((e as Error).message); }
  };

  if (!stats) return <div className="page">{error ? <div className="banner banner--error" role="alert">{error}</div> : <p className="muted">Loading dashboard…</p>}</div>;
  const days = stats.messages_per_day;
  const maxDay = Math.max(1, ...days.map((d) => d.count));
  const rated = stats.feedback.up + stats.feedback.down;

  return (
    <div className="page page--wide">
      <h1>Dashboard</h1>
      <p className="page__lead">Every number below is computed from stored conversations. Nothing is estimated.</p>
      {error && <div className="banner banner--error" role="alert">{error}</div>}

      <div className="cards">
        <Card label="Conversations" value={stats.totals.conversations} hint={`${stats.totals.user_messages} customer messages`} />
        <Card label="Answered from documents" value={stats.answers.rag_total - stats.answers.abstained} hint={`${stats.answers.rag_total} questions reached retrieval`} />
        <Card label="Not in documents" value={pct(stats.answers.abstain_rate)} hint="share of retrieval questions" />
        <Card label="Avg. generation time" value={stats.answers.avg_latency_ms === null ? "—" : `${(stats.answers.avg_latency_ms / 1000).toFixed(1)}s`} hint="excludes cached answers" />
        <Card label="Answers with unverified figures" value={stats.answers.flagged_numbers} hint="numbers not found in the sources" />
        <Card label="Served from cache" value={pct(stats.answers.cache_hit_rate)} hint={`${stats.totals.cache_entries} cached answers`} />
        <Card label="Rated helpful" value={rated ? pct(stats.feedback.up / rated) : "—"} hint={`${stats.feedback.up} up · ${stats.feedback.down} down`} />
      </div>

      <div className="grid2">
        <section className="panel">
          <h2>Customer messages, last {days.length} days</h2>
          <div className="daychart" role="img" aria-label="Messages per day">
            {days.map((d) => (
              <div key={d.date} className="daychart__col" title={`${d.date}: ${d.count}`}>
                <div className="daychart__bar" style={{ height: `${(d.count / maxDay) * 100}%` }} />
              </div>
            ))}
          </div>
          <div className="daychart__axis muted"><span>{days[0]?.date}</span><span>{days[days.length - 1]?.date}</span></div>
        </section>
        <section className="panel">
          <h2>Escalations</h2>
          <BarList data={stats.escalations_by_reason} labels={REASONS} />
          <h2 className="panel__sub">Conversation status</h2>
          <BarList data={stats.conversations_by_status} />
          <h2 className="panel__sub">Detected intents</h2>
          <BarList data={stats.intents} />
        </section>
      </div>

      <section className="panel">
        <h2>Questions the documents couldn’t answer</h2>
        <p className="muted">The most common gaps in your knowledge base.</p>
        {stats.top_unanswered.length === 0 ? <p className="muted">None yet.</p> : (
          <ul className="plainlist">{stats.top_unanswered.map((q) => <li key={q.question}><span>{q.question}</span><span className="pill pill--processing">{q.count}×</span></li>)}</ul>
        )}
      </section>

      <section className="panel">
        <h2>Recent “not helpful” ratings</h2>
        {stats.recent_negative_feedback.length === 0 ? <p className="muted">None yet.</p> : (
          <ul className="plainlist">{stats.recent_negative_feedback.map((f, i) => <li key={i}><span>{f.question ?? "(question unavailable)"}{f.comment && <span className="muted"> — “{f.comment}”</span>}</span></li>)}</ul>
        )}
      </section>

      <section className="panel">
        <h2>Users</h2>
        <ul className="plainlist plainlist--users">
          {users.map((u) => (
            <li key={u.id}>
              <span className="doc__name">{u.email}{u.id === me?.id && <span className="muted"> (you)</span>}</span>
              <label className="sr-only" htmlFor={`role-${u.id}`}>Role for {u.email}</label>
              <select id={`role-${u.id}`} value={u.role} disabled={u.id === me?.id} onChange={(e) => void patch(u, { role: e.target.value as Role })}>
                <option value="user">user</option><option value="agent">agent</option><option value="admin">admin</option>
              </select>
              <button className="btn btn--ghost" disabled={u.id === me?.id} onClick={() => void patch(u, { is_active: !u.is_active })}>{u.is_active ? "Deactivate" : "Reactivate"}</button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
