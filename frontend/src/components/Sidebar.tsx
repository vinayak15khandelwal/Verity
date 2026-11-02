import { NavLink } from "react-router-dom";
import type { Conversation, User } from "../lib/types";

interface Props {
  user: User;
  conversations: Conversation[];
  activeId: string | null;
  onDelete: (id: string) => void;
  onSignOut: () => void;
}

const link = ({ isActive }: { isActive: boolean }) => `navlink${isActive ? " navlink--active" : ""}`;

export default function Sidebar({ user, conversations, activeId, onDelete, onSignOut }: Props) {
  const isAgent = user.role === "agent" || user.role === "admin";
  return (
    <nav className="sidebar" id="sidebar" aria-label="Main">
      <div className="brand brand--large">Verity</div>
      <div className="sidebar__links">
        <NavLink to="/" end className={link}>New conversation</NavLink>
        {isAgent && <NavLink to="/agent" className={link}>Agent inbox</NavLink>}
        {user.role === "admin" && <NavLink to="/dashboard" className={link}>Dashboard</NavLink>}
        {user.role === "admin" && <NavLink to="/library" className={link}>Library</NavLink>}
      </div>
      <h2 className="sidebar__heading">Conversations</h2>
      <ul className="convlist">
        {conversations.length === 0 && <li className="convlist__empty">Your conversations will appear here.</li>}
        {conversations.map((c) => (
          <li key={c.id} className={`convlist__item${c.id === activeId ? " convlist__item--active" : ""}`}>
            <NavLink to={`/c/${c.id}`} className="convlist__link" title={c.title}>
              {c.title}
              {c.status === "escalated" && <span className="dot dot--amber" title="Waiting for a human agent" />}
            </NavLink>
            <button className="iconbtn" aria-label={`Delete conversation: ${c.title}`} onClick={() => onDelete(c.id)}>×</button>
          </li>
        ))}
      </ul>
      <div className="sidebar__user">
        <div className="sidebar__email" title={user.email}>{user.email}</div>
        <div className="muted sidebar__role">{user.role}</div>
        <button className="linkbtn" onClick={onSignOut}>Sign out</button>
      </div>
    </nav>
  );
}
