import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";
import { ApiError, errorMessage, requestKey } from "../api/http";
import { getLines, startRun, stopRun } from "../api/operations";
import type { Line } from "../api/operations";
import { useAuth } from "../context/AuthContext";
import { runLabels } from "../lib/labels";
import { usePolling } from "../lib/polling";

function readDuration(storageKey: string, line: Line): string {
  try {
    const saved = Number(localStorage.getItem(storageKey));
    if (Number.isInteger(saved) && saved >= 1 && saved <= line.max_duration_seconds) return String(saved);
  } catch {
    // The form still works when browser storage is disabled.
  }
  return String(line.default_duration_seconds);
}

function LineRow({ line, userId, canOperate, refresh }: {
  line: Line; userId: string; canOperate: boolean; refresh: () => void;
}) {
  const { line_id, name, active_run: run } = line;
  const formId = `start-${line_id}`;
  const storageKey = `steelvision:duration:${userId}:${line_id}`;
  const [duration, setDuration] = useState(() => readDuration(storageKey, line));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const startAttempt = useRef<{ seconds: number; key: string } | null>(null);

  function setRunDuration(value: string) {
    setDuration(value);
    const seconds = Number(value);
    if (!Number.isInteger(seconds) || seconds < 1 || seconds > line.max_duration_seconds) return;
    try {
      localStorage.setItem(storageKey, value);
    } catch {
      // The selected duration remains available in the form.
    }
  }

  async function sendCommand(command: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await command();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      refresh();
      setBusy(false);
    }
  }

  function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (run || busy) return;
    const seconds = Number(duration);
    if (!Number.isInteger(seconds) || seconds < 1 || seconds > line.max_duration_seconds) return;
    const attempt = startAttempt.current?.seconds === seconds ? startAttempt.current : { seconds, key: requestKey() };
    startAttempt.current = attempt;
    void sendCommand(async () => {
      try {
        await startRun(line_id, seconds, attempt.key);
        startAttempt.current = null;
      } catch (failure) {
        if (failure instanceof ApiError && failure.status < 500) startAttempt.current = null;
        throw failure;
      }
    });
  }

  return (
    <tr>
      <th scope="row">{name}</th>
      <td><span className="signal" data-state={run?.status}>{run ? runLabels[run.status] : "Свободна"}</span></td>
      {canOperate && <td>
        <form id={formId} onSubmit={start}>
          <input
            className="duration"
            type="number"
            min={1}
            max={line.max_duration_seconds}
            step={1}
            required
            disabled={busy}
            aria-label={`Длительность запуска, с (${name})`}
            value={duration}
            onChange={(event) => setRunDuration(event.target.value)}
          />
        </form>
      </td>}
      {canOperate && <td>
        <div className="actions">
          <button type="submit" form={formId} disabled={busy || !!run}>Запустить</button>
          <button
            type="button"
            disabled={busy || !run?.can_stop}
            onClick={() => { if (run?.can_stop) void sendCommand(() => stopRun(run.run_id)); }}
          >Остановить</button>
        </div>
        {error && <p className="row-error" role="alert">{error}</p>}
      </td>}
      <td><Link to={`/lines/${encodeURIComponent(line_id)}`} aria-label={`Очередь (${name})`}>Очередь</Link></td>
    </tr>
  );
}

export function LinesPage() {
  const { user } = useAuth();
  const canOperate = user?.role === "operator";
  const { data: lines, error, refresh } = usePolling(getLines);
  return (
    <>
      <div className="page-heading">
        <h1>Производственные линии</h1>
        {lines && <p>Назначено: {lines.length} · Активные запуски: {lines.filter((line) => line.active_run).length}</p>}
      </div>
      {error && <p role="alert">{error}</p>}
      {!lines && !error && <p role="status">Загрузка…</p>}
      {lines?.length === 0 && <p>Вам пока не назначены линии.</p>}
      {user && !!lines?.length && (
        <div className="table-scroll">
          <table aria-label="Производственные линии">
            <thead>
              <tr>
                <th scope="col">Линия</th>
                <th scope="col">Состояние</th>
                {canOperate && <th scope="col">Длительность запуска, с</th>}
                {canOperate && <th scope="col">Управление</th>}
                <th scope="col">Снимки</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((line) => <LineRow key={line.line_id} line={line} userId={user.id} canOperate={canOperate} refresh={refresh} />)}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
