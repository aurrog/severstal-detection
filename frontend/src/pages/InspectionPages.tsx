import { useCallback } from "react";
import { Link, useParams } from "react-router-dom";
import { getFrame, getLineQueue, getLineRuns, getLines, getRun, getRunFrames, imageUrl } from "../api/operations";
import type { PageRequest, Frame, Run } from "../api/operations";
import { FrameList, PageControls } from "../components/Tables";
import { formatDate, formatPercent, inspectionLabels, runLabels, runReasons, segmentationLabels } from "../lib/labels";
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
                  <td>{runLabels[run.status]}</td>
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
  const { data: frame, error } = usePolling(load);
  const result = frame?.inspection;
  const back = frame?.run_id ? `/runs/${frame.run_id}` : frame ? "/uploads" : "/";

  return (
    <>
      <Link to={back}>{frame?.run_id ? "К кадрам запуска" : frame ? "К моим загрузкам" : "Все линии"}</Link>
      <h1>{frame?.sequence_no != null ? `Кадр №${frame.sequence_no}` : "Снимок"}</h1>
      {error && <p role="alert">{error}</p>}
      {!frame && !error && <p role="status">Загрузка…</p>}
      {frame && result && (
        <>
          <p>{frame.source === "manual" ? "Ручная загрузка" : "Производственная линия"} · {formatDate(frame.received_at)}</p>
          <img className="original" src={imageUrl(frame.frame_id)} alt="Исходный снимок" />
          <p>Статус проверки: {inspectionLabels[result.status]}</p>
          {result.error_code && <p>Код ошибки: {result.error_code}</p>}
          {result.probability !== null && <p>
            Вероятность дефекта: {formatPercent(result.probability)} · Порог: {formatPercent(result.threshold)}
          </p>}
          {result.segmentation_status && <p>Сегментация: {segmentationLabels[result.segmentation_status]}</p>}
          {result.segmentation_error_code && <p>Код ошибки сегментации: {result.segmentation_error_code}</p>}
          {result.masks.length > 0 && (
            <ul>
              {result.masks.map((mask) => (
                <li key={mask.class_id}>
                  <a href={mask.url}>Маска класса {mask.class_id}</a> ({mask.area_pixels.toLocaleString("ru-RU")} пикс.)
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </>
  );
}
