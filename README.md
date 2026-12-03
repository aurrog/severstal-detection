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

1. Откройте [веб-интерфейс](http://localhost:8000/) и войдите как
   `operator1` с паролем `local-operator-one` из `.env.mvp.example`.
2. На странице «Линии» задайте длительность работы в секундах и нажмите
   «Запустить». Инициатор может остановить активный запуск кнопкой «Остановить».
3. Нажмите «Очередь» в строке линии, чтобы увидеть ожидающие и обрабатываемые
   кадры. Чтобы открыть результаты, выберите запуск в истории и затем нужный кадр.
4. В разделе «Ручная загрузка» выберите JPEG или PNG до 25 МБ и отправьте их на
   обработку. Снимки и результаты появятся в списке «Мои загрузки».

[Swagger UI](http://localhost:8000/docs) доступен для работы с API.
Остановить стенд можно командой `docker compose --env-file .env.mvp down`.

## Результаты сегментации

Один воркер обрабатывает оба источника. При вероятности CNN от 0,5 он запускает
U-Net, а к каждому из четырёх классов применяет отдельный пиксельный порог
`SEGMENTATION_THRESHOLD` (0,5 по умолчанию). Путь к ONNX и его контрольную сумму
задают `SEGMENTATION_MODEL_FILE` и `SEGMENTATION_MODEL_SHA256`. Compose использует
бейзлайн из `ml/models/baseline_unet_segmentator` по умолчанию.

В `GET /api/frames/{frame_id}` поле `inspection.segmentation_status` сообщает
состояние этапа.

| Состояние | Результат |
| --- | --- |
| `null` | Проверка ожидает CNN, выполняет её или завершилась ошибкой CNN |
| `skipped_below_threshold` | Вероятность CNN ниже порога |
| `pending` | Вероятность уже сохранена, сегментация выполняется или ожидает повтора |
| `completed` | Доступны четыре слоя PNG, в том числе пустые |
| `failed` | Вероятность CNN доступна, причина указана в `segmentation_error_code` |
| `unavailable` | У проверки нет назначенной версии сегментатора |

Каждый элемент `inspection.masks` содержит `class_id` (1–4), размеры слоя,
`area_pixels`, `area_fraction` и ссылку `url` на
`GET /api/frames/{frame_id}/masks/{class_id}`. Пиксели PNG имеют значения
0 и 255. Размер слоя соответствует изображению с учётом EXIF-ориентации, поэтому
для наложения следует использовать размеры из самого слоя. Слои могут пересекаться.
Файлы хранятся в отдельном постоянном томе `masks`.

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
