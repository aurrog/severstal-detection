import { useCallback, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";
import { getAnalytics, getJournal } from "../api/reports";
import type { ReportFilters } from "../api/reports";
import { getLines } from "../api/operations";
import type { Line, PageRequest, Frame } from "../api/operations";
import { PageControls } from "../components/Tables";
import { useAuth } from "../context/AuthContext";
import { formatDate, formatPercent, inspectionLabels, reviewLabels, segmentationLabels } from "../lib/labels";
import { usePage, usePolling } from "../lib/polling";

function localDate(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

function dateFilters(from: string, to: string): ReportFilters {
  const filters: ReportFilters = {};
  if (from) filters.received_from = new Date(`${from}T00:00:00`).toISOString();
  if (to) {
    const nextDay = new Date(`${to}T00:00:00`);
    nextDay.setDate(nextDay.getDate() + 1);
    filters.received_before = nextDay.toISOString();
  }
  return filters;
}

function Filters({ lines, productionOnly, from = "", to = "", onApply }: {
  lines: Line[]; productionOnly: boolean; from?: string; to?: string; onApply: (filters: ReportFilters) => void;
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const filters = dateFilters(String(values.get("from") ?? ""), String(values.get("to") ?? ""));
    for (const [field, raw] of values) {
      if (field === "to" || field === "from") continue;
      const value = String(raw).trim();
      if (value) filters[field] = value;
    }
    onApply(filters);
  }

  return (
    <form className="fields" onSubmit={submit}>
      <fieldset className="filter-fields">
        <legend>Фильтры</legend>
        <label>Дата приёма с<input name="from" type="date" defaultValue={from} /></label>
        <label>Дата приёма по<input name="to" type="date" defaultValue={to} /></label>
        {!productionOnly && <label>Источник
          <select name="source"><option value="">Все</option><option value="line">Линия</option><option value="manual">Ручная загрузка</option></select>
        </label>}
        <label>Линия
          <select name="line_id">
            <option value="">Все назначенные</option>
            {lines.map((line) => <option key={line.line_id} value={line.line_id}>{line.name}</option>)}
          </select>
        </label>
        <label>Статус проверки
          <select name="status">
            <option value="">Любой</option>
            {Object.entries(inspectionLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label>Статус сегментации
          <select name="segmentation_status">
            <option value="">Любой</option>
            {Object.entries(segmentationLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label>Класс с ненулевой маской
          <select name="class_id"><option value="">Все</option>{[1, 2, 3, 4].map((id) => <option key={id}>{id}</option>)}</select>
        </label>
        <label>Решение инженера
          <select name="review_decision">
            <option value="">Любое</option><option value="unreviewed">Без решения</option>
            {Object.entries(reviewLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label>Версия классификатора<input name="model_version" maxLength={100} /></label>
        <label>Лист<input name="sheet_id" maxLength={80} /></label>
        <label>Партия<input name="batch_id" maxLength={80} /></label>
      </fieldset>
      <button type="submit">Показать</button>
    </form>
  );
}

function JournalRows({ filters, lines }: { filters: ReportFilters; lines: Line[] }) {
  const load = useCallback<PageRequest<Frame>>((...args) => getJournal(filters, ...args), [filters]);
  const { items, error, index, hasNext, setIndex } = usePage(load, false);
  return (
    <section>
      {error && <p role="alert">{error}</p>}
      {!items && !error && <p role="status">Загрузка…</p>}
      {items?.length === 0 && <p>Проверок по этим условиям нет.</p>}
      {!!items?.length && <div className="table-scroll">
        <table aria-label="Журнал проверок">
          <thead><tr>
            <th scope="col">Время приёма</th><th scope="col">Снимок</th><th scope="col">Источник</th>
            <th scope="col">Лист</th><th scope="col">Партия</th><th scope="col">Статус</th>
            <th scope="col">Вероятность CNN</th><th scope="col">Сегментация</th>
          </tr></thead>
          <tbody>{items.map((frame) => (
            <tr key={frame.frame_id}>
              <td>{formatDate(frame.received_at)}</td>
              <td><Link to={`/frames/${frame.frame_id}`}>{frame.sequence_no === null
                ? `Снимок ${frame.frame_id.slice(0, 8)}` : `Кадр №${frame.sequence_no}`}</Link></td>
              <td>{frame.line_id ? lines.find((line) => line.line_id === frame.line_id)?.name ?? frame.line_id : "Ручная загрузка"}</td>
              <td>{frame.sheet_id ?? "—"}</td><td>{frame.batch_id ?? "—"}</td>
              <td>{inspectionLabels[frame.inspection.status]}</td>
              <td>{frame.inspection.probability === null ? "—" : formatPercent(frame.inspection.probability)}</td>
              <td>{frame.inspection.segmentation_status ? segmentationLabels[frame.inspection.segmentation_status] : "—"}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>}
      <PageControls index={index} hasNext={hasNext} setIndex={setIndex} />
    </section>
  );
}

export function JournalPage() {
  const { user } = useAuth();
  const { data: lines = [], error } = usePolling(getLines, false);
  const [query, setQuery] = useState<{ filters: ReportFilters; revision: number }>({ filters: {}, revision: 0 });
  return (
    <>
      <h1>Журнал проверок</h1>
      {error && <p role="alert">{error}</p>}
      <Filters lines={lines} productionOnly={user?.role === "manager"} onApply={(filters) => {
        setQuery((previous) => ({ filters, revision: previous.revision + 1 }));
      }} />
      <JournalRows key={query.revision} filters={query.filters} lines={lines} />
    </>
  );
}

function AnalyticsReport() {
  const { data: lines = [], error: lineError } = usePolling(getLines, false);
  const today = new Date();
  const start = new Date(today);
  start.setDate(start.getDate() - 29);
  const from = localDate(start);
  const to = localDate(today);
  const [filters, setFilters] = useState(() => dateFilters(from, to));
  const load = useCallback((signal: AbortSignal) => getAnalytics(filters, signal), [filters]);
  const { data, error } = usePolling(load, false);
  return (
    <>
      {lineError && <p role="alert">{lineError}</p>}
      <Filters lines={lines} productionOnly from={from} to={to} onApply={setFilters} />
      {error && <p role="alert">{error}</p>}
      {!data && !error && <p role="status">Загрузка…</p>}
      {data && (
        <>
          <section>
            <h2>Проверки по линиям</h2>
            {data.lines.length === 0 ? <p>Проверок по этим условиям нет.</p> : <div className="table-scroll">
              <table aria-label="Проверки по линиям">
                <thead><tr>
                  <th scope="col">Линия</th><th scope="col">Принято</th><th scope="col">Ожидают результата</th>
                  <th scope="col">Готово</th><th scope="col">Ошибки</th><th scope="col">Оценены CNN</th>
                  <th scope="col">Не ниже порога CNN</th><th scope="col">Сегментировано</th>
                </tr></thead>
                <tbody>{data.lines.map((line) => (
                  <tr key={line.line_id}>
                    <th scope="row">{lines.find((item) => item.line_id === line.line_id)?.name ?? line.line_id}</th>
                    <td>{line.received}</td><td>{line.pending}</td><td>{line.completed}</td><td>{line.failed}</td>
                    <td>{line.classified}</td><td>{line.above_threshold}</td><td>{line.segmented}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>}
          </section>
          <section>
            <h2>Снимки с ненулевой маской по классам</h2>
            <table aria-label="Снимки по классам">
              <thead><tr><th scope="col">Класс</th><th scope="col">Снимки</th></tr></thead>
              <tbody>{data.classes.map((item) => (
                <tr key={item.class_id}><th scope="row">{item.class_id}</th><td>{item.count}</td></tr>
              ))}</tbody>
            </table>
          </section>
        </>
      )}
    </>
  );
}

export function AnalyticsPage() {
  const { user } = useAuth();
  return <><h1>Аналитика</h1>{user?.role === "manager" ? <AnalyticsReport /> : <p role="alert">Аналитика доступна менеджеру.</p>}</>;
}
