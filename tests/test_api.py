from __future__ import annotations

from fastapi.testclient import TestClient

from .conftest import register


def test_health_reports_version_and_empty_queue(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["version"] == "0.11"
    assert payload["queue"] == 0
    assert payload["games"] == 0


def test_register_login_me_logout(client: TestClient) -> None:
    registered = register(client, "auth_user")
    assert registered["user"]["username"] == "auth_user"
    assert registered["user"]["rating"] == 1200
    assert registered["server_version"] == "0.11"
    assert registered["token"]

    me = client.get(
        "/auth/me", headers={"Authorization": f"Bearer {registered['token']}"}
    )
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "auth_user"

    login = client.post(
        "/auth/login", json={"username": "auth_user", "password": "pass"}
    )
    assert login.status_code == 200
    assert login.json()["token"]

    logout = client.post(
        "/auth/logout", headers={"Authorization": f"Bearer {login.json()['token']}"}
    )
    assert logout.status_code == 200
    assert logout.json() == {"ok": True}

    after_logout = client.get(
        "/auth/me", headers={"Authorization": f"Bearer {login.json()['token']}"}
    )
    assert after_logout.status_code == 401


def test_register_rejects_duplicate_and_invalid_credentials(client: TestClient) -> None:
    register(client, "duplicate_user")

    duplicate = client.post(
        "/auth/register", json={"username": "duplicate_user", "password": "pass"}
    )
    assert duplicate.status_code == 409

    invalid_name = client.post(
        "/auth/register", json={"username": "bad/name", "password": "pass"}
    )
    assert invalid_name.status_code == 400

    empty_password = client.post(
        "/auth/register", json={"username": "empty_password", "password": ""}
    )
    assert empty_password.status_code == 400

    wrong_password = client.post(
        "/auth/login", json={"username": "duplicate_user", "password": "wrong"}
    )
    assert wrong_password.status_code == 401


def test_leaderboard_is_sorted_and_scoped(client: TestClient) -> None:
    register(client, "low_rated")
    high = register(client, "high_rated")
    client.post(
        "/auth/register", json={"username": "another_player", "password": "pass"}
    )

    # Поднимаем рейтинг одного пользователя напрямую через БД.
    from app.db import SessionLocal
    from app.models import User

    with SessionLocal() as db:
        user = db.get(User, high["user"]["id"])
        assert user is not None
        user.rating = 1450
        user.wins = 5
        user.draws = 2
        user.losses = 3
        db.commit()

    response = client.get("/leaderboard")
    assert response.status_code == 200
    payload = response.json()
    assert payload["server_version"] == "0.11"
    names = [entry["username"] for entry in payload["players"]]
    assert names[0] == "high_rated"
    assert set(names) == {"low_rated", "high_rated", "another_player"}
    assert payload["players"][0]["rating"] == 1450
    assert payload["players"][0]["wins"] == 5
    assert payload["players"][0]["draws"] == 2
    assert payload["players"][0]["losses"] == 3
    assert payload["players"][0]["winrate"] == 50.0
