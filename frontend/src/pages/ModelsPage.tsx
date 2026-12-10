import { useState } from "react";
import { errorMessage } from "../api/http";
import { activateModel, getAudit, getModels } from "../api/models";
import type { ModelCatalog, ModelKind } from "../api/models";
import { PageControls } from "../components/Tables";
import { useAuth } from "../context/AuthContext";
import { formatDate, formatPercent } from "../lib/labels";
import { usePage, usePolling } from "../lib/polling";

const kinds = { classifier: "Классификатор", segmenter: "Сегментатор" } as const;
const actionNames: Record<string, string> = {
  model_registered: "Регистрация модели", model_activated: "Смена версии модели",
  engineering_review: "Решение инженера", user_created: "Создание пользователя",
  user_deleted: "Удаление пользователя",
  access_updated: "Изменение прав", line_started: "Запуск линии",
  line_stop_requested: "Остановка линии", segmentation_requested: "Ручная сегментация",
};

function VersionTable({ kind, catalog, refresh }: { kind: ModelKind; catalog: ModelCatalog; refresh: () => void }) {
  const versions = catalog.versions.filter((version) => version.kind === kind);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function activate(id: string) {
    setBusy(true);
    setError("");
    try {
      await activateModel(kind, id);
      refresh();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h2>{kinds[kind]}</h2>
      {error && <p role="alert">{error}</p>}
      {versions.length === 0 ? <p>Ожидаем регистрации версий в MLflow.</p> : <div className="table-scroll">
        <table aria-label={kinds[kind]}>
          <thead><tr>
            <th scope="col">Версия MLflow</th><th scope="col">SHA‑256</th>
            <th scope="col">Порог</th><th scope="col">Регистрация</th><th scope="col">Состояние</th>
          </tr></thead>
          <tbody>{versions.map((version) => (
            <tr key={version.id}>
              <th scope="row">{version.registry_version}</th>
              <td><code title={version.sha256}>{version.sha256.slice(0, 12)}</code></td>
              <td>{formatPercent(version.threshold)}</td><td>{formatDate(version.created_at)}</td>
              <td>{catalog.active[kind] === version.id ? <span className="signal" data-state="active">Активна</span> : (
                <button type="button" disabled={busy} onClick={() => void activate(version.id)}>Активировать</button>
              )}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>}
    </section>
  );
}

function AuditLog() {
  const { items, error, index, setIndex, hasNext } = usePage(getAudit, 3000);
  return (
    <section>
      <h2>Аудит</h2>
      {error && <p role="alert">{error}</p>}
      {items?.length === 0 && <p>Событий пока нет.</p>}
      {!!items?.length && <div className="table-scroll">
        <table aria-label="События аудита">
          <thead><tr>
            <th scope="col">Время</th><th scope="col">Действие</th><th scope="col">Объект</th>
            <th scope="col">Пользователь</th><th scope="col">MLflow</th>
          </tr></thead>
          <tbody>{items.map((entry) => (
            <tr key={entry.id}>
              <td>{formatDate(entry.occurred_at)}</td>
              <td><details><summary>{actionNames[entry.action] ?? entry.action}</summary>
                <pre className="audit-details">{JSON.stringify(entry.details, null, 2)}</pre>
              </details></td>
              <td>{entry.subject}</td><td>{entry.actor_id ?? "Система"}</td>
              <td>{entry.mlflow_run_id ? <code title={entry.mlflow_run_id}>{entry.mlflow_run_id.slice(0, 10)}</code>
                : "Ожидает отправки"}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>}
      <PageControls index={index} setIndex={setIndex} hasNext={hasNext} />
    </section>
  );
}

function ModelAdmin() {
  const { data: catalog, error, refresh } = usePolling(getModels);

  return (
    <>
      {error && <p role="alert">{error}</p>}
      {!catalog && !error && <p role="status">Загрузка…</p>}
      {catalog && (Object.keys(kinds) as ModelKind[]).map((kind) =>
        <VersionTable key={kind} kind={kind} catalog={catalog} refresh={refresh} />
      )}
      <AuditLog />
    </>
  );
}

export function ModelsPage() {
  const { user } = useAuth();
  return <><h1>Модели и аудит</h1>{user?.role === "admin" ? <ModelAdmin />
    : <p role="alert">Управление моделями и аудит доступны администратору.</p>}</>;
}
