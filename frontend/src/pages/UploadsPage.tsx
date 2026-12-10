import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ApiError, errorMessage, requestKey } from "../api/http";
import { getUploads, uploadImage } from "../api/operations";
import type { FrameMetadata } from "../api/operations";
import { FrameList } from "../components/Tables";
import { useAuth } from "../context/AuthContext";

const MAX_FILE_BYTES = 25 * 1024 * 1024;

interface SelectedFile {
  file: File;
  key: string;
  metadata?: FrameMetadata;
}

export function UploadsPage() {
  const { user } = useAuth();
  const canUpload = user?.role === "operator";
  const [files, setFiles] = useState<SelectedFile[]>([]);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const [acceptedCount, setAcceptedCount] = useState(0);
  const [revision, setRevision] = useState(0);
  const activeUpload = useRef<AbortController | null>(null);

  useEffect(() => () => activeUpload.current?.abort(), []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || files.length === 0) return;
    const input = event.currentTarget.elements.namedItem("images") as HTMLInputElement;
    const form = new FormData(event.currentTarget);
    const capturedAt = String(form.get("captured_at") ?? "");
    const metadata = {
      sheet_id: String(form.get("sheet_id") ?? "").trim(),
      batch_id: String(form.get("batch_id") ?? "").trim(),
      captured_at: capturedAt ? new Date(capturedAt).toISOString() : undefined,
    };
    const controller = new AbortController();
    activeUpload.current = controller;
    setBusy(true);
    setErrors([]);
    setAcceptedCount(0);

    const nextErrors: string[] = [];
    const failed: SelectedFile[] = [];
    let accepted = 0;
    for (const selection of files) {
      if (controller.signal.aborted) return;
      const { file, key } = selection;
      const submittedMetadata = selection.metadata ?? metadata;
      if (file.size > MAX_FILE_BYTES) {
        nextErrors.push(`${file.name} — размер превышает 25 МБ.`);
        continue;
      }
      try {
        await uploadImage(file, submittedMetadata, key, controller.signal);
        accepted += 1;
      } catch (failure) {
        if (controller.signal.aborted) return;
        nextErrors.push(`${file.name} — ${errorMessage(failure)}`);
        if (!(failure instanceof ApiError) || failure.status >= 500) failed.push({ ...selection, metadata: submittedMetadata });
      }
    }

    if (controller.signal.aborted) return;
    activeUpload.current = null;
    input.value = "";
    setFiles(failed);
    setErrors(nextErrors);
    setAcceptedCount(accepted);
    if (accepted > 0) setRevision((value) => value + 1);
    setBusy(false);
  }

  return (
    <>
      <h1>{canUpload ? "Ручная загрузка" : "Мои загрузки"}</h1>
      {canUpload && <form className="fields panel" onSubmit={(event) => void submit(event)} aria-busy={busy}>
        <label>
          Изображения JPEG или PNG, до 25 МБ каждое
          <input
            name="images"
            type="file"
            accept=".jpg,.jpeg,.png,image/jpeg,image/png"
            multiple
            disabled={busy}
            onChange={(event) => {
              setFiles(Array.from(event.target.files ?? [], (file) => ({ file, key: requestKey() })));
              setErrors([]);
              setAcceptedCount(0);
            }}
          />
        </label>
        <fieldset className="filter-fields" disabled={busy || files.some((selection) => selection.metadata !== undefined)}>
          <legend>Метаданные для выбранных файлов</legend>
          <label>Лист<input name="sheet_id" maxLength={80} /></label>
          <label>Партия<input name="batch_id" maxLength={80} /></label>
          <label>Время съёмки<input name="captured_at" type="datetime-local" /></label>
        </fieldset>
        <button type="submit" disabled={busy || files.length === 0}>
          {busy ? "Загрузка…" : errors.length > 0 && files.length > 0 ? "Повторить отправку" : "Отправить на обработку"}
        </button>
      </form>}
      {acceptedCount > 0 && <p role="status">Принято на обработку: {acceptedCount}.</p>}
      {errors.length > 0 && <ul role="alert">{errors.map((error, index) => <li key={index}>{error}</li>)}</ul>}

      <section>
        {canUpload && <h2>Мои загрузки</h2>}
        <FrameList key={revision} fetchPage={getUploads} empty="Загруженных снимков пока нет." label="Мои загрузки" />
      </section>
    </>
  );
}
