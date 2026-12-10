import { Link } from "react-router-dom";
import type { Frame, PageRequest } from "../api/operations";
import { formatDate, formatPercent, inspectionLabels } from "../lib/labels";
import { usePage } from "../lib/polling";

export function PageControls({ index, hasNext, setIndex }: {
  index: number;
  hasNext: boolean;
  setIndex: (index: number) => void;
}) {
  if (index === 0 && !hasNext) return null;
  return (
    <div className="actions pager">
      <button type="button" disabled={index === 0} onClick={() => setIndex(index - 1)}>Назад</button>
      <span>Страница {index + 1}</span>
      <button type="button" disabled={!hasNext} onClick={() => setIndex(index + 1)}>Дальше</button>
    </div>
  );
}

export function FrameList({ fetchPage, empty, queue = false, label }: {
  fetchPage: PageRequest<Frame>;
  empty: string;
  queue?: boolean;
  label: string;
}) {
  const { items, error, index, hasNext, setIndex } = usePage(fetchPage);
  return (
    <>
      {error && <p role="alert">{error}</p>}
      {!items && !error && <p role="status">Загрузка…</p>}
      {items?.length === 0 && <p>{index ? "На этой странице нет снимков." : empty}</p>}
      {!!items?.length && (
        <div className="table-scroll">
          <table aria-label={label}>
            <thead>
              <tr>
                <th scope="col">Снимок</th>
                <th scope="col">Время приёма</th>
                <th scope="col">Статус</th>
                {!queue && <th scope="col">Вероятность дефекта</th>}
              </tr>
            </thead>
            <tbody>
              {items.map((frame) => (
                <tr key={frame.frame_id}>
                  <td><Link to={`/frames/${frame.frame_id}`}>
                    {frame.sequence_no === null ? `Снимок ${frame.frame_id.slice(0, 8)}` : `Кадр №${frame.sequence_no}`}
                  </Link></td>
                  <td>{formatDate(frame.received_at)}</td>
                  <td><span className="signal" data-state={frame.inspection.status}>{inspectionLabels[frame.inspection.status]}</span></td>
                  {!queue && <td>{frame.inspection.probability === null ? "—" : formatPercent(frame.inspection.probability)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <PageControls index={index} hasNext={hasNext} setIndex={setIndex} />
    </>
  );
}
