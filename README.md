# SteelVision · Severstal Detection

Учебный стенд контроля поверхности стального проката. Два HTTP-имитатора подают кадры с линий. Оператор также может загрузить JPEG или PNG. Воркер оценивает вероятность дефекта с помощью CNN. При достижении порога U-Net формирует четыре слоя масок. Слой может быть пустым.

## Быстрый запуск демонстрации

Из корня ветки `codex/demonstration` запустите команду. Нужны Docker с Compose v2 или новее и Python 3.9+.

```sh
python3 scripts/demonstration.py up
```

Команда собирает образы, применяет миграции и запускает стенд на [localhost:18080](http://localhost:18080/). При первой подготовке две линии отправляют синтетические снимки из [demonstration](demonstration), а CNN и U-Net обрабатывают их через обычную очередь. В журнале и аналитике видны результаты этих запусков.

| Роль | Логин | Пароль | Что показать |
| --- | --- | --- | --- |
| Оператор | `operator1` | `local-operator-one` | Запуск и остановка линии, очередь, история, пакетная загрузка снимков |
| Инженер | `engineer` | `local-engineer-demo` | Журнал → кадр с сегментацией → слои, площадь масок, решение и история правок |
| Менеджер | `manager` | `local-manager-demo` | Аналитика назначенных линий, графики приёма и распределения масок, фильтры |
| Администратор | `admin` | `local-admin-demo` | Учётные записи, доступ к линиям, роли, версии моделей и аудит |

Снимки синтетические. Они подходят для показа интерфейса и обработки, а качество моделей оценивается на размеченных данных. Стенд с указанными учётными записями слушает только loopback. Образы приложения и тома выделены для отдельного проекта Compose `steelvision-demonstration`. Если порт занят, передайте `--port 18081` при запуске. Для остановки с сохранением данных выполните `python3 scripts/demonstration.py down`.

## Что реализовано

- Управление двумя линиями с настраиваемой длительностью запуска. Обработка продолжается после закрытия браузера. Ручная пакетная загрузка принимает JPEG/PNG до 25 МБ на файл. Метаданные кадра могут включать лист, партию и время съёмки.
- Очередь в PostgreSQL, повтор обработки после сбоя, сохранение оригиналов и результатов. Карточка кадра показывает вероятность CNN, рекомендацию, площадь и переключаемые слои масок. Оператор с отдельным правом может запросить U-Net вручную.
- Решения инженера хранятся отдельно от прогноза и имеют историю изменений. Права на линии ограничивают доступ к результатам, журналу и аналитике. Владелец видит свои ручные загрузки.
- Администратор создаёт и удаляет учётные записи, назначает доступ и переключает активные версии моделей. Версия и пороги фиксируются при постановке задания. Изменения попадают в аудит, который воркер доставляет в MLflow.

## Стек

| Слой | Компоненты |
| --- | --- |
| Интерфейс | React 19, TypeScript, Vite, CSS. Собранные файлы обслуживает FastAPI |
| API и фоновая обработка | Python 3.14, FastAPI, Uvicorn, SQLAlchemy, Alembic, отдельный воркер |
| ML | PyTorch для обучения. Для инференса ONNX Runtime, CNN и U-Net. Реестр моделей и аудит в MLflow |
| Данные и развёртывание | PostgreSQL 17, файловые тома для оригиналов, масок и моделей, Docker Compose |

## Запуск со своими снимками

Если рабочей копии ещё нет, клонируйте исходный репозиторий командой `git clone https://github.com/aurrog/severstal-detection.git`. Для запуска демонстрационной сборки нужна рабочая копия ветки `codex/demonstration`.

Из корня рабочей копии выполните команды ниже. Подготовьте каталог с минимум четырьмя JPEG или PNG. Скрипт скопирует по два файла для каждого имитатора.

```sh
cp .env.mvp.example .env.mvp
python3 -m line_simulator.prepare_samples /path/to/photos
docker compose --env-file .env.mvp up --build --wait
```

Откройте [интерфейс](http://localhost:8000/) или [Swagger UI](http://localhost:8000/docs). При начальной инициализации из `.env.mvp` создаются операторы и администратор. Инженера и менеджера добавьте в разделе «Пользователи» и назначьте им линии. `docker compose --env-file .env.mvp down` останавливает сервисы с сохранением томов.

Для импорта автономного ONNX до 128 МиБ передайте файл воркеру. Поддерживаемые типы — `classifier` и `segmenter`. Файл проверяется по SHA‑256 и контракту входа и выхода. Активную версию выбирает администратор в разделе «Модели и аудит».

```sh
docker compose --env-file .env.mvp exec -T worker \
  python -m backend.app.registry segmenter --threshold 0.5 < /path/to/segmenter.onnx
```

## Проверки и восстановление

Для сквозной приёмки нужны Docker Compose, Node.js 24, Python 3.14, [uv](https://docs.astral.sh/uv/) и снимки с результатами по обе стороны порога CNN. Хотя бы один снимок должен давать ненулевую маску. Пути берутся из `.env.mvp.example` или из файла, указанного через `ACCEPTANCE_ENV_FILE`.

```sh
uv sync --locked
npm ci --prefix frontend/acceptance
(cd frontend/acceptance && npx playwright install --no-shell chromium)
ACCEPTANCE_PYTHON=.venv/bin/python scripts/acceptance.sh
```

Сценарий проверяет роли, обработку снимков и наложение масок, смену модели, аудит после временной недоступности MLflow и восстановление. Цели учебного ТЗ — автоматическая обработка до 5 с, открытие интерфейса и карточки до 3 с, аналитика на 10 000 записях за 30 суток до 5 с и восстановление до 30 минут. Демонстрационная сборка прошла локальную приёмку на CPU и Chromium. Замеры на целевом ускорителе и в штатной сети требуют отдельного прогона. Подробности указаны в [спецификации](AGENT.md).

Для прогона на NVIDIA подключите `compose.accelerator.yaml` через `COMPOSE_FILE=compose.yaml:compose.accelerator.yaml`, укажите `STEELVISION_ACCELERATOR_IMAGE` и `ORT_EXECUTION_PROVIDER=CUDAExecutionProvider`. Флаг `ACCEPTANCE_REQUIRE_ACCELERATOR=1` требует ускоритель.

Резервная копия включает PostgreSQL, оригиналы, маски, версии ONNX и данные MLflow. Восстановление требует новое имя Compose-проекта и новые тома.

```sh
python3 scripts/snapshot.py backup --project severstal-detection /path/to/new-backup
API_PORT=18084 PUBLIC_ORIGIN=http://localhost:18084 \
  python3 scripts/snapshot.py restore --project steelvision-restored /path/to/new-backup
```

Для учёта простоя вызывайте `scripts/availability.py probe` из мониторинга раз в минуту. `scripts/availability.py report` рассчитывает простой и интервалы без данных. Целевой годовой простой до 5 часов оценивается по накопленному журналу.

## Работа с ML

Для обучения установите ML-зависимости. Примите условия доступа к [датасету Kaggle](https://www.kaggle.com/competitions/severstal-steel-defect-detection/data).

```sh
uv sync --locked --group ml
uv run --locked --group ml kaggle auth login
uv run --locked --group ml kaggle competitions download severstal-steel-defect-detection \
  --path ml/data/severstal-steel-defect-detection --unzip
```

Ноутбуки находятся в [ml/notebooks](ml/notebooks), модели — в [ml/models](ml/models).
