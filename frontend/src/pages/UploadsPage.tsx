import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ApiError, errorMessage, requestKey } from "../api/http";
import { getUploads, uploadImage } from "../api/operations";
import { FrameList } from "../components/Tables";

const MAX_FILE_BYTES = 25 * 1024 * 1024;

interface SelectedFile {
  file: File;
  key: string;
}

export function UploadsPage() {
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
      if (file.size > MAX_FILE_BYTES) {
        nextErrors.push(`${file.name} — размер превышает 25 МБ.`);
        continue;
      }
      try {
        await uploadImage(file, key, controller.signal);
        accepted += 1;
      } catch (failure) {
        if (controller.signal.aborted) return;
        nextErrors.push(`${file.name} — ${errorMessage(failure)}`);
        if (!(failure instanceof ApiError) || failure.status >= 500) failed.push(selection);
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
      <h1>Ручная загрузка</h1>
      <form className="fields" onSubmit={(event) => void submit(event)} aria-busy={busy}>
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
        <button type="submit" disabled={busy || files.length === 0}>
          {busy ? "Загрузка…" : errors.length > 0 && files.length > 0 ? "Повторить отправку" : "Отправить на обработку"}
        </button>
      </form>
      {acceptedCount > 0 && <p role="status">Принято на обработку: {acceptedCount}.</p>}
      {errors.length > 0 && <ul role="alert">{errors.map((error, index) => <li key={index}>{error}</li>)}</ul>}

      <section>
        <h2>Мои загрузки</h2>
        <FrameList key={revision} fetchPage={getUploads} empty="Загруженных снимков пока нет." label="Мои загрузки" />
      </section>
    </>
  );
}
