const messages: Record<string, string> = {
  authentication_required: "Сеанс завершён. Войдите снова.",
  invalid_credentials: "Неверный логин или пароль.",
  origin_forbidden: "Адрес сайта не совпадает с адресом, настроенным на сервере.",
  line_not_found: "Линия недоступна.",
  line_busy: "Линия уже запущена.",
  only_initiator_can_stop: "Остановить линию может оператор, который её запустил.",
  run_not_found: "Запуск недоступен.",
  run_closed: "Запуск уже завершён.",
  duration_out_of_range: "Длительность запуска выходит за допустимые пределы.",
  operator_required: "Действие доступно оператору.",
  manager_required: "Аналитика доступна менеджеру.",
  admin_required: "Настройки пользователей доступны администратору.",
  force_segmentation_forbidden: "У вас нет разрешения на принудительную сегментацию.",
  classification_not_ready: "Принудительную сегментацию можно запустить после получения прогноза CNN.",
  segmenter_unavailable: "Сегментатор недоступен.",
  idempotency_conflict: "Ключ запроса уже использован для другого действия.",
  invalid_frame_metadata: "Проверьте номер листа, номер партии и время съёмки.",
  frame_metadata_conflict: "Для повторной загрузки используйте исходные метаданные.",
  invalid_date_range: "Дата окончания должна быть не раньше даты начала.",
  unknown_line: "Выбрана неизвестная линия.",
  username_taken: "Этот логин уже занят.",
  cannot_change_own_admin_role: "Изменить свою роль администратора нельзя.",
  user_not_found: "Пользователь не найден.",
  cannot_delete_own_account: "Свой аккаунт удалить нельзя.",
  user_has_active_run: "У пользователя есть активный запуск линии. Дождитесь его завершения.",
  engineer_required: "Решение доступно инженеру.",
  review_unavailable: "Решение можно сохранить после окончания обработки кадра линии.",
  review_changed: "В журнале появилось более новое решение. Сверьте его перед сохранением.",
  model_version_not_found: "Версия модели не найдена.",
  model_artifact_unavailable: "Файл версии модели недоступен.",
  frame_not_found: "Изображение недоступно.",
  file_too_large: "Размер файла превышает 25 МБ.",
  image_dimensions_too_large: "Размер изображения в пикселях превышает допустимый.",
  invalid_image: "Не удалось прочитать изображение. Выберите исправный JPEG или PNG.",
  invalid_request: "Проверьте введённые данные.",
};

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly code?: string) {
    super(code && Object.hasOwn(messages, code)
      ? messages[code]
      : `Не удалось выполнить запрос (HTTP ${status}).`);
  }
}

export const sessionEvents = new EventTarget();

export async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, { credentials: "same-origin", cache: "no-store", ...options })
    .catch((error: unknown) => {
      if (options?.signal?.aborted) throw error;
      throw new Error("Не удалось связаться с сервером.");
    });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const code = body?.detail?.code;
    if (code === "authentication_required") sessionEvents.dispatchEvent(new Event("expired"));
    throw new ApiError(response.status, code);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Не удалось выполнить действие.";
}

export function requestKey(): string {
  return crypto.getRandomValues(new Uint32Array(4)).join("-");
}
