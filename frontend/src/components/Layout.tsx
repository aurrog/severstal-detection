import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { errorMessage } from "../api/http";
import { useAuth } from "../context/AuthContext";
import { roleLabels } from "../lib/labels";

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

  return (
    <>
      {user && (
        <header className="page-header">
          <div className="header-inner">
            <nav aria-label="Основная навигация">
              <NavLink end to="/">Линии</NavLink>
              <NavLink to="/uploads">{user.role === "operator" ? "Ручная загрузка" : "Мои загрузки"}</NavLink>
              <NavLink to="/journal">Журнал</NavLink>
              {user.role === "manager" && <NavLink to="/analytics">Аналитика</NavLink>}
              {user.role === "admin" && <NavLink to="/users">Пользователи</NavLink>}
              {user.role === "admin" && <NavLink to="/models">Модели и аудит</NavLink>}
            </nav>
            <div className="actions">
              <span>{user.username} · {roleLabels[user.role]}</span>
              <button type="button" onClick={() => void signOut()} disabled={busy}>Выйти</button>
            </div>
          </div>
        </header>
      )}
      <main className="page">
        {user && error && <p role="alert">{error}</p>}
        <Outlet />
      </main>
    </>
  );
}
