import logging
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import token_urlsafe

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from . import admin, auth, images, line_runs, reports
from .config import Settings
from .db import connect
from .errors import ApiError

logger = logging.getLogger("uvicorn.error")


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings or Settings.from_env()
        app.state.engine = connect(app.state.settings.database_url)
        app.state.dummy_hash = auth.passwords.hash(token_urlsafe(32))
        try:
            yield
        finally:
            app.state.engine.dispose()

    app = FastAPI(
        title="SteelVision AI",
        lifespan=lifespan,
        redoc_url=None,
        swagger_ui_parameters={"withCredentials": True},
        openapi_tags=[{
            "name": auth.AUTH_TAG,
            "description": (
                "Для входа откройте POST /api/session, нажмите Try it out и отправьте логин и пароль. "
                "Браузер сохранит cookie и будет отправлять её с запросами из Swagger."
            ),
        }],
    )
    app.include_router(auth.router)
    app.include_router(line_runs.router)
    app.include_router(images.router)
    app.include_router(reports.router)
    app.include_router(admin.router)
    app.include_router(line_runs.internal)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        fields = [
            {"field": ".".join(str(part) for part in item["loc"]), "type": item["type"]}
            for item in error.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": {"code": "invalid_request", "fields": fields}})

    @app.get("/health", include_in_schema=False, dependencies=[Depends(auth.authenticate_probe)])
    def health():
        try:
            with app.state.engine.connect() as conn:
                conn.execute(text("SELECT 1 FROM inspections LIMIT 1"))
            folder = app.state.settings.originals
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=folder) as handle:
                handle.write(b"ready")
                handle.flush()
        except (SQLAlchemyError, OSError) as error:
            logger.warning("API readiness check failed: %s", type(error).__name__)
            raise ApiError(503, "api_not_ready") from error
        return {"message": "Service is working", "ready": True}

    frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if (frontend / "index.html").is_file() and (frontend / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="web-assets")

        @app.get("/", include_in_schema=False)
        @app.get("/login", include_in_schema=False)
        @app.get("/uploads", include_in_schema=False)
        @app.get("/journal", include_in_schema=False)
        @app.get("/analytics", include_in_schema=False)
        @app.get("/users", include_in_schema=False)
        @app.get("/models", include_in_schema=False)
        @app.get("/lines/{line_id}", include_in_schema=False)
        @app.get("/runs/{run_id}", include_in_schema=False)
        @app.get("/frames/{frame_id}", include_in_schema=False)
        def web_app():
            return FileResponse(frontend / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
