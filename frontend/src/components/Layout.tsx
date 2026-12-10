import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { errorMessage } from "../api/http";
import { useAuth } from "../context/AuthContext";
import { roleLabels } from "../lib/labels";

function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark" aria-hidden="true" />
      <div>
        <strong>SteelVision</strong>
        <span>Контроль стального проката</span>
      </div>
    </div>
  );
}

export function Layout() {
  const { user, logout } = useAuth();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function signOut() {
    setBusy(true);
    setError("");
    try {
      await logout();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  if (!user) {
    return (
      <main className="login-shell">
        <header className="login-mast"><Brand /></header>
        <Outlet />
      </main>
    );
  }

  return (
    <div className="app-shell">
      <a className="skip-link" href="#content">Перейти к содержимому</a>
      <header className="sidebar">
        <Brand />
        <nav className="sidebar-nav" aria-label="Основная навигация">
          <div className="nav-group">
            <NavLink end to="/">Линии</NavLink>
            <NavLink to="/uploads">{user.role === "operator" ? "Ручная загрузка" : "Мои загрузки"}</NavLink>
            <NavLink to="/journal">Журнал</NavLink>
          </div>
          {user.role === "manager" && <div className="nav-group">
            <NavLink to="/analytics">Аналитика</NavLink>
          </div>}
          {user.role === "admin" && <div className="nav-group">
            <NavLink to="/users">Пользователи</NavLink>
            <NavLink to="/models">Модели и аудит</NavLink>
          </div>}
        </nav>
        <div className="session">
          <div className="session-account">
            <strong>{user.username}</strong>
            <span>{roleLabels[user.role]}</span>
          </div>
          <button type="button" className="sign-out" onClick={() => void signOut()} disabled={busy}>Выйти</button>
        </div>
      </header>
      <main id="content" className="page" tabIndex={-1}>
        {error && <p role="alert">{error}</p>}
        <Outlet />
      </main>
    </div>
  );
}
