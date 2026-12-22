import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Frame, Line, Run } from "./api/operations";
import { AuthProvider } from "./context/AuthContext";

const account = { id: "operator-id", username: "operator1", role: "operator", can_force_segmentation: false };
const line: Line = {
  line_id: "line-1", name: "Линия 1", active_run: null, default_duration_seconds: 45, max_duration_seconds: 120,
};
const queuedFrame: Frame = {
  frame_id: "frame-123", source: "line", line_id: "line-1", run_id: "run-id", sequence_no: 2,
  received_at: "2026-12-03T08:00:00Z", sheet_id: null, batch_id: null, captured_at: null,
  inspection: {
    status: "queued", model_version: "test-model", threshold: 0.5, probability: null, error_code: null,
    segmentation_status: null, segmentation_error_code: null, forced_segmentation_requested_at: null, masks: [],
  },
};

function mockApi(handler: (url: string, init?: RequestInit) => Response) {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => handler(url, init)));
}

function renderApp(path = "/") {
  render(<MemoryRouter initialEntries={[path]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
  return userEvent.setup();
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

it("входит через API и возвращается к очереди запрошенной линии", async () => {
  let signedIn = false;
  mockApi((url, init) => {
    if (url === "/api/me") return Response.json({ detail: { code: "authentication_required" } }, { status: 401 });
    if (url === "/api/session" && init?.method === "POST") {
      const credentials = JSON.parse(String(init.body));
      expect(credentials.username).toBe("operator1");
      if (credentials.password !== "correct") {
        return Response.json({ detail: { code: "invalid_credentials" } }, { status: 401 });
      }
      signedIn = true;
      return Response.json(account);
    }
    expect(signedIn).toBe(true);
    if (url === "/api/lines") return Response.json([line]);
    if (url.startsWith("/api/lines/line-1/queue?")) return Response.json([queuedFrame]);
    if (url.startsWith("/api/lines/line-1/runs?")) return Response.json([]);
    throw new Error(`Unexpected request ${url}`);
  });
  const user = renderApp("/lines/line-1");

  await user.type(await screen.findByLabelText("Логин"), "operator1");
  const password = screen.getByLabelText("Пароль");
  await user.type(password, "wrong");
  await user.click(screen.getByRole("button", { name: "Войти" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Неверный логин или пароль.");
  await user.clear(password);
  await user.type(password, "correct");
  await user.click(screen.getByRole("button", { name: "Войти" }));

  const queue = await screen.findByRole("table", { name: "Очередь изображений" });
  expect(within(queue).getByRole("link", { name: "Кадр №2" })).toHaveAttribute("href", "/frames/frame-123");
  expect(within(queue).getByText("В очереди")).toBeVisible();
});

it("запускает линию с указанной длительностью и останавливает тот же запуск", async () => {
  let active: Run | null = null;
  let startKey: string | null = null;
  mockApi((url, init) => {
    if (url === "/api/me") return Response.json(account);
    if (url === "/api/lines") return Response.json([{ ...line, active_run: active }]);
    if (url === "/api/lines/line-1/runs" && init?.method === "POST") {
      startKey = new Headers(init.headers).get("Idempotency-Key");
      expect(JSON.parse(String(init.body))).toEqual({ duration_seconds: 17 });
      active = {
        run_id: "run-id", line_id: "line-1", status: "running", duration_seconds: 17,
        created_at: queuedFrame.received_at, reason: null, can_stop: true,
      };
      return Response.json(active, { status: 202 });
    }
    if (url === "/api/runs/run-id/stop" && init?.method === "POST") {
      active = null;
      return Response.json({ status: "stopped" }, { status: 202 });
    }
    throw new Error(`Unexpected request ${url}`);
  });
  const user = renderApp();

  const duration = await screen.findByRole("spinbutton", { name: /Длительность запуска/ });
  expect(duration).toHaveValue(45);
  expect(duration).toHaveAttribute("max", "120");
  await user.clear(duration);
  await user.type(duration, "17");
  await user.click(screen.getByRole("button", { name: "Запустить" }));
  expect(await screen.findByText("Работает")).toBeVisible();
  expect(startKey).toBeTruthy();
  expect(localStorage.getItem("steelvision:duration:operator-id:line-1")).toBe("17");

  await user.click(screen.getByRole("button", { name: "Остановить" }));
  expect(await screen.findByText("Свободна")).toBeVisible();
  expect(screen.getByRole("button", { name: "Остановить" })).toBeDisabled();
});

it("отправляет оригиналы и повторяет только временно отклонённый файл с прежним ключом", async () => {
  const submitted: Array<{ name: string; key: string | null }> = [];
  const uploads: Frame[] = [];
  mockApi((url, init) => {
    if (url === "/api/me") return Response.json(account);
    if (url.startsWith("/api/uploads?")) return Response.json(uploads);
    if (url === "/api/uploads" && init?.method === "POST") {
      const file = (init.body as FormData).get("file") as File;
      submitted.push({ name: file.name, key: new Headers(init.headers).get("Idempotency-Key") });
      if (submitted.length === 2) return Response.json({}, { status: 503 });
      const frame = {
        ...queuedFrame, frame_id: `upload-${submitted.length}`, source: "manual" as const, line_id: null,
        sequence_no: null, run_id: null,
      };
      uploads.unshift(frame);
      return Response.json({ frame_id: frame.frame_id }, { status: 202 });
    }
    throw new Error(`Unexpected request ${url}`);
  });
  const user = renderApp("/uploads");

  await user.upload(await screen.findByLabelText(/Изображения JPEG или PNG/), [
    new File(["jpeg"], "first.jpg", { type: "image/jpeg" }),
    new File(["png"], "second.png", { type: "image/png" }),
  ]);
  await user.click(screen.getByRole("button", { name: "Отправить на обработку" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("second.png");
  await user.click(screen.getByRole("button", { name: "Повторить отправку" }));

  await waitFor(() => expect(within(screen.getByRole("table", { name: "Мои загрузки" })).getAllByRole("link")).toHaveLength(2));
  expect(submitted.map(({ name }) => name)).toEqual(["first.jpg", "second.png", "second.png"]);
  expect(submitted[1]?.key).toBeTruthy();
  expect(submitted[2]?.key).toBe(submitted[1]?.key);
});

it("показывает ручную сегментацию только по разрешению из карточки и обновляет её статус", async () => {
  const belowThreshold: Frame = {
    ...queuedFrame,
    inspection: {
      ...queuedFrame.inspection, status: "completed", probability: 0.3, segmentation_status: "skipped_below_threshold",
    },
  };
  let queued = false;
  mockApi((url, init) => {
    if (url === "/api/me") return Response.json({ ...account, can_force_segmentation: true });
    if (url === "/api/frames/frame-123/segmentation") {
      expect(init?.method).toBe("POST");
      expect(new Headers(init?.headers).get("Idempotency-Key")).toBeTruthy();
      queued = true;
      return Response.json({}, { status: 202 });
    }
    if (url === "/api/frames/frame-123") {
      const inspection = queued ? { ...belowThreshold.inspection, status: "queued", segmentation_status: "pending" }
        : belowThreshold.inspection;
      return Response.json({ ...belowThreshold, inspection, can_force_segmentation: !queued,
        can_review: false, recommendation: "no_defect", reviews: [] });
    }
    throw new Error(`Unexpected request ${url}`);
  });
  const user = renderApp("/frames/frame-123");

  await user.click(await screen.findByRole("button", { name: "Принудительно сегментировать" }));
  expect(await screen.findByText(/Ожидается результат/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Принудительно сегментировать" })).not.toBeInTheDocument();
  expect(screen.getByText(/30 %/)).toBeVisible();
});

it("удаляет только выбранный аккаунт после явного подтверждения", async () => {
  const admin = { ...account, id: "admin-id", username: "admin", role: "admin", line_ids: [] };
  const target = { ...account, line_ids: [] };
  let deleted = false;
  mockApi((url, init) => {
    if (url === "/api/me") return Response.json(admin);
    if (url === "/api/admin/users") return Response.json({
      users: deleted ? [admin] : [admin, target], lines: {},
    });
    if (url === "/api/admin/users/operator-id" && init?.method === "DELETE") {
      deleted = true;
      return new Response(null, { status: 204 });
    }
    throw new Error(`Unexpected request ${url}`);
  });
  const user = renderApp("/users");
  const ownSummary = await screen.findByText("admin · Администратор", { selector: "summary" });
  await user.click(ownSummary);
  expect(within(ownSummary.parentElement!).queryByRole("button", { name: "Удалить аккаунт" })).not.toBeInTheDocument();

  await user.click(screen.getByText("operator1 · Оператор", { selector: "summary" }));
  await user.click(screen.getByRole("button", { name: "Удалить аккаунт" }));
  await user.click(screen.getByRole("button", { name: "Отмена" }));
  expect(deleted).toBe(false);
  await user.click(screen.getByRole("button", { name: "Удалить аккаунт" }));
  await user.click(screen.getByRole("button", { name: "Подтвердить удаление" }));

  expect(await screen.findByText("Аккаунт operator1 удалён.")).toBeVisible();
  await waitFor(() => expect(screen.queryByText("operator1 · Оператор", { selector: "summary" })).not.toBeInTheDocument());
  expect(screen.getByText("admin · Администратор", { selector: "summary" })).toBeVisible();
});
