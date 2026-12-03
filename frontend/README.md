# Веб-интерфейс SteelVision

При запуске Compose по инструкции в корневом README фронтенд собирается автоматически и доступен на http://localhost:8000/.

## Локальная разработка

В корне проекта запустите API и остальные сервисы стенда. Для Vite укажите его адрес в `PUBLIC_ORIGIN`, чтобы API принимал запросы входа и изменения данных.

```sh
PUBLIC_ORIGIN=http://localhost:5173 docker compose --env-file .env.mvp up --build --wait
cd frontend
npm ci
npm run dev
```

Откройте http://localhost:5173/. Vite проксирует запросы `/api` на `http://127.0.0.1:8000`. Если API слушает другой порт, задайте `API_PROXY_TARGET` в `frontend/.env`.

```sh
npm test
npm run build
```
