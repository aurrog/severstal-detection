import { useCallback, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { forceSegmentation, getFrame, getLineQueue, getLineRuns, getLines, getRun, getRunFrames } from "../api/operations";
import { ApiError, errorMessage, requestKey } from "../api/http";
import type { PageRequest, Frame, Run } from "../api/operations";
import { FrameList, PageControls } from "../components/Tables";
import { EngineeringReview, ImageLayers } from "../components/EngineerCard";
import { formatDate, formatPercent, inspectionLabels, recommendationLabels, runLabels, runReasons, segmentationLabels } from "../lib/labels";
import { usePage, usePolling } from "../lib/polling";

function RunHistory({ fetchPage }: { fetchPage: PageRequest<Run> }) {
  const { items, error, index, hasNext, setIndex } = usePage(fetchPage);
  return (
    <section>
      <h2>Запуски</h2>
      {error && <p role="alert">{error}</p>}
      {!items && !error && <p role="status">Загрузка…</p>}
      {items?.length === 0 && <p>На этой странице нет запусков.</p>}
      {!!items?.length && (
        <div className="table-scroll">
          <table aria-label="Запуски линии">
            <thead>
              <tr>
                <th scope="col">Время запуска</th>
                <th scope="col">Длительность, с</th>
                <th scope="col">Статус</th>
              </tr>
            </thead>
            <tbody>
              {items.map((run) => (
                <tr key={run.run_id}>
                  <td><Link to={`/runs/${run.run_id}`}>{formatDate(run.created_at)}</Link></td>
                  <td>{run.duration_seconds}</td>
                  <td><span className="signal" data-state={run.status}>{runLabels[run.status]}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <PageControls index={index} hasNext={hasNext} setIndex={setIndex} />
    </section>
  );
}

export function LinePage() {
  const { lineId = "" } = useParams();
  const { data: lines, error } = usePolling(getLines);
  const line = lines?.find((item) => item.line_id === lineId);
  const queue = useCallback<PageRequest<Frame>>((...args) => getLineQueue(lineId, ...args), [lineId]);
  const runs = useCallback<PageRequest<Run>>((...args) => getLineRuns(lineId, ...args), [lineId]);

  return (
    <>
      <Link to="/">Все линии</Link>
      <h1>{line?.name ?? "Линия"}</h1>
      {error && <p role="alert">{error}</p>}
      {!lines && !error && <p role="status">Загрузка…</p>}
      {lines && !line && <p role="alert">Линия недоступна.</p>}
      {line && (
        <>
          <section>
            <h2>Очередь изображений</h2>
            <FrameList fetchPage={queue} empty="В очереди нет снимков." label="Очередь изображений" queue />
          </section>
          <RunHistory fetchPage={runs} />
        </>
      )}
    </>
  );
}

export function RunPage() {
  const { runId = "" } = useParams();
  const load = useCallback((signal: AbortSignal) => getRun(runId, signal), [runId]);
  const frames = useCallback<PageRequest<Frame>>((...args) => getRunFrames(runId, ...args), [runId]);
  const { data: run, error } = usePolling(load);
  const reason = run?.reason && Object.hasOwn(runReasons, run.reason) ? runReasons[run.reason] : null;

  return (
    <>
      <Link to={run ? `/lines/${encodeURIComponent(run.line_id)}` : "/"}>{run ? "К очереди линии" : "Все линии"}</Link>
      <h1>Запуск линии</h1>
      {error && <p role="alert">{error}</p>}
      {!run && !error && <p role="status">Загрузка…</p>}
      {run && (
        <>
          <p>{runLabels[run.status]} · {formatDate(run.created_at)} · Длительность {run.duration_seconds} с</p>
          {reason && <p>{reason}</p>}
          <dl className="counts">
            <div><dt>Принято</dt><dd>{run.counts.received}</dd></div>
            <div><dt>В очереди</dt><dd>{run.counts.queued}</dd></div>
            <div><dt>В обработке</dt><dd>{run.counts.processing}</dd></div>
            <div><dt>Готово</dt><dd>{run.counts.completed}</dd></div>
            <div><dt>Ошибки</dt><dd>{run.counts.failed}</dd></div>
          </dl>
          <section>
            <h2>Кадры запуска</h2>
            <FrameList key={runId} fetchPage={frames} empty="Кадры ещё не поступили." label="Кадры запуска" />
          </section>
        </>
      )}
    </>
  );
}

export function FramePage() {
  const { frameId = "" } = useParams();
  const load = useCallback((signal: AbortSignal) => getFrame(frameId, signal), [frameId]);
  const { data: frame, error, refresh } = usePolling(load);
  const [forcing, setForcing] = useState(false);
  const [forceError, setForceError] = useState("");
  const [accepted, setAccepted] = useState(false);
  const forceKey = useRef<string | null>(null);
  const result = frame?.inspection;
  const back = frame?.run_id ? `/runs/${frame.run_id}` : frame ? "/uploads" : "/";

  async function segment() {
    if (forcing || !frame?.can_force_segmentation) return;
    forceKey.current ??= requestKey();
    setForcing(true);
    setForceError("");
    setAccepted(false);
    try {
      await forceSegmentation(frameId, forceKey.current);
      forceKey.current = null;
      setAccepted(true);
    } catch (failure) {
      if (failure instanceof ApiError && failure.status < 500) forceKey.current = null;
      setForceError(errorMessage(failure));
    } finally {
      refresh();
      setForcing(false);
    }
  }

  return (
    <>
      <Link to={back}>{frame?.run_id ? "К кадрам запуска" : frame ? "К моим загрузкам" : "Все линии"}</Link>
      <h1>{frame?.sequence_no != null ? `Кадр №${frame.sequence_no}` : "Снимок"}</h1>
      {error && <p role="alert">{error}</p>}
      {!frame && !error && <p role="status">Загрузка…</p>}
      {frame && result && (
        <>
          <p className="frame-meta">{frame.source === "manual" ? "Ручная загрузка" : "Производственная линия"} · {formatDate(frame.received_at)}</p>
          <div className="frame-grid">
            <section className="panel">
              <h2>Снимок и маски</h2>
              <ImageLayers frame={frame} />
            </section>
            <section className="panel">
              <h2>Результат проверки</h2>
              <dl className="frame-info">
                <div><dt>Статус</dt><dd><span className="signal" data-state={result.status}>{inspectionLabels[result.status]}</span></dd></div>
                {result.error_code && <div><dt>Код ошибки</dt><dd>{result.error_code}</dd></div>}
                {result.probability !== null && <div><dt>Вероятность дефекта</dt><dd>{formatPercent(result.probability)} · Порог {formatPercent(result.threshold)}</dd></div>}
                <div><dt>Рекомендация модели</dt><dd>{recommendationLabels[frame.recommendation]}</dd></div>
                {result.segmentation_status && <div><dt>Сегментация</dt><dd>{segmentationLabels[result.segmentation_status]}</dd></div>}
                {result.forced_segmentation_requested_at && <div><dt>Запрошена вручную</dt><dd>{formatDate(result.forced_segmentation_requested_at)}</dd></div>}
                {result.segmentation_error_code && <div><dt>Код ошибки сегментации</dt><dd>{result.segmentation_error_code}</dd></div>}
                <div><dt>Версия классификатора</dt><dd><code>{result.model_version}</code></dd></div>
                {frame.sheet_id && <div><dt>Лист</dt><dd>{frame.sheet_id}</dd></div>}
                {frame.batch_id && <div><dt>Партия</dt><dd>{frame.batch_id}</dd></div>}
                {frame.captured_at && <div><dt>Время съёмки</dt><dd>{formatDate(frame.captured_at)}</dd></div>}
              </dl>
              {frame.can_force_segmentation && <div className="actions">
                <button className="button-primary" type="button" disabled={forcing} onClick={() => void segment()}>
                  {forcing ? "Отправка…" : "Принудительно сегментировать"}
                </button>
              </div>}
              {accepted && <p role="status">Запрос на сегментацию принят.</p>}
              {forceError && <p role="alert">{forceError}</p>}
            </section>
          </div>
          {frame.line_id && <EngineeringReview frame={frame} refresh={refresh} />}
        </>
      )}
    </>
  );
}
