import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Navigate, Route, Routes, useLocation, useMatch, useNavigate } from "react-router-dom";
import AgentInbox from "./components/AgentInbox";
import ChatView from "./components/ChatView";
import Dashboard from "./components/Dashboard";
import Library from "./components/Library";
import Login from "./components/Login";
import Sidebar from "./components/Sidebar";
import { api } from "./lib/api";
import { useAuth } from "./lib/auth";
import type { Conversation, Role } from "./lib/types";

function RequireRole({ roles, children }: { roles: Role[]; children: ReactNode }) {
  const { user } = useAuth();
  return user && roles.includes(user.role) ? <>{children}</> : <Navigate to="/" replace />;
}

export default function App() {
  const { user, loading, logout } = useAuth();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [navOpen, setNavOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const activeId = useMatch("/c/:id")?.params.id ?? null;

  const refresh = useCallback(async () => {
    try {
      setConversations(await api.conversations());
    } catch {
      /* the sidebar degrades silently; the chat view reports connectivity problems itself */
    }
  }, []);

  useEffect(() => { if (user) void refresh(); else setConversations([]); }, [user, refresh]);
  useEffect(() => setNavOpen(false), [location.pathname]);

  const remove = async (id: string) => {
    if (!window.confirm("Delete this conversation? This cannot be undone.")) return;
    await api.deleteConversation(id);
    if (id === activeId) navigate("/");
    await refresh();
  };

  if (loading) return <div className="splash" role="status">Loading…</div>;
  if (!user) return <Login />;

  return (
    <div className={`shell${navOpen ? " shell--nav-open" : ""}`}>
      <header className="topbar">
        <button className="btn btn--ghost" aria-expanded={navOpen} aria-controls="sidebar" onClick={() => setNavOpen((v) => !v)}>
          Menu
        </button>
        <span className="brand">Verity</span>
      </header>
      <Sidebar user={user} conversations={conversations} activeId={activeId} onDelete={remove} onSignOut={logout} />
      <div className="scrim" onClick={() => setNavOpen(false)} aria-hidden="true" />
      <main className="main">
        <Routes>
          <Route path="/library" element={<RequireRole roles={["admin"]}><Library /></RequireRole>} />
          <Route path="/dashboard" element={<RequireRole roles={["admin"]}><Dashboard /></RequireRole>} />
          <Route path="/agent" element={<RequireRole roles={["agent", "admin"]}><AgentInbox /></RequireRole>} />
          {/* One element for "/" and "/c/:id" so a new conversation doesn't remount when its URL appears. */}
          <Route path="*" element={<ChatView onChanged={refresh} />} />
        </Routes>
      </main>
    </div>
  );
}
