# Severstal Detection

## Требования

- Git и Docker с Docker Compose.
- Python 3 для подготовки снимков. Для работы с ML нужны Python 3.14 и [uv](https://docs.astral.sh/uv/).

## Установка

Клонируйте репозиторий и скопируйте настройки стенда.

```sh
git clone https://github.com/aurrog/severstal-detection.git
cd severstal-detection
cp .env.mvp.example .env.mvp
```

Укажите путь к локальному каталогу, где есть хотя бы четыре JPEG или PNG.
Команда подготовит по два снимка для каждого эмулятора.

```sh
python3 -m line_simulator.prepare_samples /path/to/photos
docker compose --env-file .env.mvp up --build --wait
```

## Использование

1. Откройте [Swagger UI](http://localhost:8000/docs). В `POST /api/session`
   нажмите **Try it out** и войдите как `operator1` с паролем `local-operator-one`.
2. Выберите линию через `GET /api/lines` и запустите её через
   `POST /api/lines/{line_id}/runs`. Кадры и прогнозы появятся в
   `GET /api/runs/{run_id}/frames`.
3. Для проверки своего снимка используйте `POST /api/uploads`, затем
   `GET /api/frames/{frame_id}`. Для каждого нового запуска или загрузки
   задавайте новый `Idempotency-Key`, например `run-001` или `upload-001`.

Инициатор может остановить запуск через `POST /api/runs/{run_id}/stop`.
Остановить стенд можно командой `docker compose --env-file .env.mvp down`.

## Работа с ML

Установите дополнительные зависимости. Для скачивания данных войдите в Kaggle
и примите условия на [странице соревнования](https://www.kaggle.com/competitions/severstal-steel-defect-detection/data).

```sh
uv sync --locked --group ml
uv run --locked --group ml kaggle auth login
uv run --locked --group ml kaggle competitions download severstal-steel-defect-detection \
  --path ml/data/severstal-steel-defect-detection --unzip
```

Ноутбуки находятся в `ml/notebooks`, модели для запуска — в `ml/models`.
