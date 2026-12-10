import type { InspectionStatus, Recommendation, ReviewDecision, RunStatus, SegmentationStatus } from "../api/operations";
import type { Role } from "../types/auth";

export const roleLabels: Record<Role, string> = {
  operator: "Оператор",
  engineer: "Инженер",
  manager: "Менеджер",
  admin: "Администратор",
};

export const reviewLabels: Record<ReviewDecision, string> = {
  confirmed_defect: "Дефект подтверждён",
  no_defect: "Дефект не подтверждён",
  needs_recheck: "Нужна повторная проверка",
};

export const recommendationLabels: Record<Recommendation, string> = {
  pending: "Ожидаем результат обработки",
  no_defect: "Дефект по данным модели не выявлен",
  review: "Проверить снимок вручную",
};

export const runLabels: Record<RunStatus, string> = {
  starting: "Запускается",
  running: "Работает",
  stopping: "Останавливается",
  completed: "Завершён",
  stopped: "Остановлен",
  failed: "Ошибка",
  timed_out: "Нет подтверждения от линии",
};

export const runReasons: Record<string, string> = {
  activation_not_dispatched: "Команда запуска не была отправлена вовремя.",
  line_confirmation_timeout: "Линия не подтвердила завершение запуска.",
  activation_rejected: "Линия отклонила команду запуска.",
  line_error: "Линия сообщила об ошибке.",
};

export const inspectionLabels: Record<InspectionStatus, string> = {
  queued: "В очереди",
  processing: "Обрабатывается",
  completed: "Готово",
  failed: "Ошибка",
};

export const segmentationLabels: Record<SegmentationStatus, string> = {
  unavailable: "Недоступна",
  skipped_below_threshold: "Пропущена по порогу классификации",
  pending: "Ожидается результат",
  completed: "Готово",
  failed: "Ошибка",
};

const dateFormat = new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "medium" });
const percentFormat = new Intl.NumberFormat("ru-RU", { style: "percent", maximumFractionDigits: 1 });

export const formatDate = (value: string) => dateFormat.format(new Date(value));
export const formatPercent = (value: number) => percentFormat.format(value);
