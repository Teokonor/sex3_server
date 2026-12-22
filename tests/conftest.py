from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

# Временная БД и каталог повторов должны быть заданы до импорта app.
TEST_ROOT = Path(tempfile.mkdtemp(prefix="sex3_server_tests_"))
SERVER_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER_ROOT))
os.environ["SEX3_DATABASE_URL"] = f"sqlite:///{(TEST_ROOT / 'test.db').as_posix()}"
os.environ.setdefault("LOG_LEVEL", "warning")

from app import main as main_module  # noqa: E402
from app import replays  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import AuthToken, User  # noqa: E402

replays.REPLAY_DIR = TEST_ROOT / "replays"
replays.INDEX_FILE = replays.REPLAY_DIR / "index.json"
replays.REPLAY_DIR.mkdir(parents=True, exist_ok=True)


@pytest.fixture(scope="session")
def client() -> TestClient:
    with TestClient(main_module.app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def isolated_state(client: TestClient):
    main_module.sessions.clear()
    main_module.waiting_creators.clear()
    main_module.waiting_finders.clear()
    main_module.waiting_private.clear()
    main_module.private_games.clear()
    main_module.games.clear()
    with SessionLocal() as db:
        db.execute(delete(AuthToken))
        db.execute(delete(User))
        db.commit()
    yield
    main_module.sessions.clear()
    main_module.waiting_creators.clear()
    main_module.waiting_finders.clear()
    main_module.waiting_private.clear()
    main_module.private_games.clear()
    main_module.games.clear()


@pytest.fixture(scope="session", autouse=True)
def cleanup_test_root():
    yield
    shutil.rmtree(TEST_ROOT, ignore_errors=True)


def register(client: TestClient, username: str, password: str = "pass") -> dict:
    response = client.post(
        "/auth/register",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()


def ws_url(token: str, version: str = "0.10.0") -> str:
    return f"/ws?token={token}&version={version}"
