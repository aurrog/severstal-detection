import { useState } from "react";
import type { FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { errorMessage } from "../api/http";
import { useAuth } from "../context/AuthContext";
import { getReturnPath } from "../lib/returnPath";

export function LoginPage() {
  const auth = useAuth();
  const { state } = useLocation();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const values = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await auth.login(String(values.get("username")), String(values.get("password")));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  if (auth.user) return <Navigate to={getReturnPath(state)} replace />;

  return (
    <div className="login">
      <h1>Вход в личный кабинет</h1>
      <form className="fields" onSubmit={(event) => void submit(event)} aria-busy={busy}>
        <label>
          Логин
          <input name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} required maxLength={80} />
        </label>
        <label>
          Пароль
          <input name="password" type="password" autoComplete="current-password" required maxLength={256} />
        </label>
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={busy}>{busy ? "Вход…" : "Войти"}</button>
      </form>
    </div>
  );
}
