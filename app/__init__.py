import os

APP_HOST = os.getenv("APP_HOST", "0.0.0.0")
APP_PORT = int(os.getenv("APP_PORT", "3322"))


def start() -> None:
    """Запуск FastAPI-сервера одним uvicorn-воркером."""
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=APP_HOST,
        port=APP_PORT,
        workers=1,
        log_level=os.getenv("LOG_LEVEL", "info"),
    )
