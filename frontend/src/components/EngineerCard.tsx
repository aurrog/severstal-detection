import { useState } from "react";
import type { FormEvent } from "react";
import { errorMessage } from "../api/http";
import { imageUrl, saveReview } from "../api/operations";
import type { FrameDetails, Review, ReviewDecision } from "../api/operations";
import { formatDate, formatPercent, reviewLabels } from "../lib/labels";

const colors = ["#d42424", "#ffae11", "#00b073", "#3f79dc"];

export function ImageLayers({ frame }: { frame: FrameDetails }) {
  const [enabled, setEnabled] = useState<number[]>([]);
  const masks = frame.inspection.masks;

  return (
    <>
      <div className="layered-image">
        <img className="original" src={imageUrl(frame.frame_id)} alt="Исходный снимок" />
        {masks.filter((mask) => enabled.includes(mask.class_id)).map((mask) => (
          <span key={mask.class_id} className="defect-layer" data-class={mask.class_id} aria-hidden="true" style={{
            maskImage: `url("${mask.url}")`, backgroundColor: colors[mask.class_id - 1],
          }} />
        ))}
      </div>
      {masks.length > 0 && (
        <fieldset className="mask-controls">
          <legend>Слои сегментации</legend>
          {masks.map((mask) => (
            <div className="actions" key={mask.class_id}>
              <label className="actions">
                <input type="checkbox" checked={enabled.includes(mask.class_id)} onChange={(event) => {
                  const checked = event.target.checked;
                  setEnabled((current) => checked ? [...current, mask.class_id] : current.filter((id) => id !== mask.class_id));
                }} />
                <span className="mask-color" aria-hidden="true" style={{ backgroundColor: colors[mask.class_id - 1] }} />
                Класс {mask.class_id}
              </label>
              <span>{mask.area_pixels.toLocaleString("ru-RU")} пикс. · {formatPercent(mask.area_fraction)}</span>
              <a href={mask.url}>Маска класса {mask.class_id}</a>
            </div>
          ))}
        </fieldset>
      )}
    </>
  );
}

function ReviewForm({ frameId, latest, onSaved }: { frameId: string; latest?: Review; onSaved: () => void }) {
  const [revision, setRevision] = useState(latest?.revision ?? 0);
  const [decision, setDecision] = useState<ReviewDecision | "">(latest?.decision ?? "");
  const [comment, setComment] = useState(latest?.comment ?? "");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const stale = (latest?.revision ?? 0) > revision;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!decision || pending || stale) return;
    setPending(true);
    setSaved(false);
    setError("");
    try {
      const updated = await saveReview(frameId, decision, comment, revision);
      setRevision(updated.reviews[0]?.revision ?? revision);
      setSaved(true);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      onSaved();
      setPending(false);
    }
  }

  return (
    <form className="fields" onSubmit={(event) => void submit(event)} aria-busy={pending}>
      <label>Решение
        <select name="decision" required value={decision} onChange={(event) => {
          setDecision(event.target.value as ReviewDecision | "");
          setSaved(false);
        }}>
          <option value="">Выберите решение</option>
          {Object.entries(reviewLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </label>
      <label>Комментарий
        <textarea name="comment" rows={3} maxLength={2000} value={comment} onChange={(event) => {
          setComment(event.target.value);
          setSaved(false);
        }} />
      </label>
      {stale && <div>
        <p role="status">В карточке есть более новое решение.</p>
        <button type="button" onClick={() => {
          setRevision(latest?.revision ?? 0);
          setDecision(latest?.decision ?? "");
          setComment(latest?.comment ?? "");
          setError("");
        }}>Загрузить последнее решение</button>
      </div>}
      <button type="submit" disabled={pending || stale || saved}>Сохранить решение</button>
      {saved && <p role="status">Решение сохранено.</p>}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

export function EngineeringReview({ frame, refresh }: { frame: FrameDetails; refresh: () => void }) {
  const latest = frame.reviews[0];
  return (
    <section className="panel">
      <h2>Решение инженера</h2>
      {latest && <>
        <p>{reviewLabels[latest.decision]} · {latest.reviewer} · {formatDate(latest.created_at)}</p>
        {latest.comment && <p className="review-comment">{latest.comment}</p>}
      </>}
      {!latest && <p>Решение ещё не сохранено.</p>}
      {frame.can_review && <ReviewForm frameId={frame.frame_id} latest={latest} onSaved={refresh} />}
      {frame.reviews.length > 1 && <details>
        <summary>Предыдущие решения</summary>
        <ol>{frame.reviews.slice(1).map((review) => <li key={review.revision}>
          {reviewLabels[review.decision]} · {review.reviewer} · {formatDate(review.created_at)}
          {review.comment && <p className="review-comment">{review.comment}</p>}
        </li>)}</ol>
      </details>}
    </section>
  );
}
