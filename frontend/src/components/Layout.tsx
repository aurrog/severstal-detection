import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { errorMessage } from "../api/http";
import { useAuth } from "../context/AuthContext";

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
              <NavLink to="/uploads">Ручная загрузка</NavLink>
            </nav>
            <div className="actions">
              <span>{user.username}</span>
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
