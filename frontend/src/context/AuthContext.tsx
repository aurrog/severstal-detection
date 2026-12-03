import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import * as api from "../api/auth";
import { errorMessage, sessionEvents } from "../api/http";
import type { User } from "../types/auth";

interface AuthContextValue {
  user: User | null;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [isReady, setIsReady] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    function expire() {
      setUser(null);
    }
    sessionEvents.addEventListener("expired", expire);
    void api.getMe(controller.signal).then((account) => {
      if (controller.signal.aborted) return;
      setUser(account);
      setIsReady(true);
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => {
      controller.abort();
      sessionEvents.removeEventListener("expired", expire);
    };
  }, [attempt]);

  if (!isReady) {
    return (
      <main className="page">
        {error ? <>
          <p role="alert">{error}</p>
          <button type="button" onClick={() => { setError(""); setAttempt(attempt + 1); }}>Повторить</button>
        </> : <p role="status">Проверка сеанса…</p>}
      </main>
    );
  }

  return (
    <AuthContext.Provider value={{
      user,
      login: async (username, password) => setUser(await api.login(username, password)),
      logout: async () => { await api.logout(); setUser(null); },
    }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("Не найден AuthProvider");
  return context;
}
