from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from .conftest import register, ws_url


def receive_until(ws, expected_type: str) -> dict:
    while True:
        message = ws.receive_json()
        if message.get("type") == expected_type:
            return message


def connect_pair(client: TestClient):
    first = register(client, "ws_first")
    second = register(client, "ws_second")
    return first["token"], second["token"]


def start_match(client: TestClient, settings: dict | None = None):
    token_a, token_b = connect_pair(client)
    ws_a = client.websocket_connect(ws_url(token_a))
    ws_b = client.websocket_connect(ws_url(token_b))
    a = ws_a.__enter__()
    b = ws_b.__enter__()
    assert receive_until(a, "hello")["server_version"] == "0.10"
    assert receive_until(b, "hello")["server_version"] == "0.10"
    a.send_json({"type": "create_match", "settings": settings or {}})
    receive_until(a, "searching")
    b.send_json({"type": "find_match"})
    match_a = receive_until(a, "match_found")
    match_b = receive_until(b, "match_found")
    return ws_a, ws_b, a, b, match_a, match_b


def close_pair(ws_a, ws_b) -> None:
    for ws in (ws_a, ws_b):
        try:
            ws.__exit__(None, None, None)
        except Exception:
            pass


def test_ws_requires_token(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as error:
        with client.websocket_connect("/ws?version=0.10.0"):
            pass
    assert error.value.code == 4401


def test_ws_rejects_incompatible_version(client: TestClient) -> None:
    token = register(client, "version_user")["token"]
    with client.websocket_connect(ws_url(token, "0.9.0")) as ws:
        message = ws.receive_json()
        assert message["type"] == "version_mismatch"
        assert message["server_version"] == "0.10"
        assert message["client_version"] == "0.9.0"


def test_ws_matchmaking_uses_creator_settings(client: TestClient) -> None:
    ws_a, ws_b, a, b, match_a, match_b = start_match(
        client,
        {
            "refill_mode": "after_three",
            "board_size": 6,
            "tarot_enabled": False,
        },
    )
    try:
        assert match_a["state"]["settings"]["refill_mode"] == "after_three"
        assert match_a["state"]["settings"]["board_size"] == 6
        assert match_b["state"]["settings"]["board_size"] == 6
        assert match_a["state"]["you"] != match_b["state"]["you"]
        assert match_a["state"]["hand"] == match_b["state"]["opponent_hand"]
        assert match_a["state"]["opponent_hand"] == match_b["state"]["hand"]
        assert match_a["state"]["hands_public"] is True
    finally:
        close_pair(ws_a, ws_b)


def test_ws_rotate_advances_turn_for_both_players(client: TestClient) -> None:
    ws_a, ws_b, a, b, match_a, match_b = start_match(
        client, {"tarot_enabled": False, "cannon_range": 2}
    )
    try:
        side_a = match_a["state"]["you"]
        side_b = match_b["state"]["you"]
        states = {side_a: a, side_b: b}
        sockets = {side_a: a, side_b: b}
        mover = match_a["state"]["current_player"]
        sockets[mover].send_json({"type": "action", "action": "rotate", "step": 1})
        for side in (side_a, side_b):
            state = receive_until(states[side], "state")["state"]
            assert state["current_player"] != mover
    finally:
        close_pair(ws_a, ws_b)


def test_ws_resign_finishes_game_for_opponent(client: TestClient) -> None:
    ws_a, ws_b, a, b, match_a, match_b = start_match(
        client, {"tarot_enabled": False}
    )
    try:
        side_a = match_a["state"]["you"]
        side_b = match_b["state"]["you"]
        sockets = {side_a: a, side_b: b}
        sockets[side_b].send_json({"type": "resign"})
        resigned = receive_until(sockets[side_b], "resigned")
        assert "rating" in resigned
        state = receive_until(sockets[side_a], "state")["state"]
        assert state["game_over"] is True
        assert state["result"]["winner"] == side_a
    finally:
        close_pair(ws_a, ws_b)


def test_private_room_create_and_join_by_code(client: TestClient) -> None:
    token_a, token_b = connect_pair(client)
    ws_a = client.websocket_connect(ws_url(token_a))
    ws_b = client.websocket_connect(ws_url(token_b))
    a = ws_a.__enter__()
    b = ws_b.__enter__()
    try:
        receive_until(a, "hello")
        receive_until(b, "hello")
        a.send_json(
            {
                "type": "create_private_match",
                "settings": {"tarot_enabled": False, "board_size": 6},
            }
        )
        created = receive_until(a, "private_room_created")
        code = created["code"]
        assert len(code) == 6 and code.isdigit()

        b.send_json({"type": "join_private", "code": code})
        match_a = receive_until(a, "match_found")
        match_b = receive_until(b, "match_found")
        assert match_a["state"]["settings"]["board_size"] == 6
        assert match_b["state"]["settings"]["board_size"] == 6
        assert match_a["state"]["you"] != match_b["state"]["you"]
    finally:
        close_pair(ws_a, ws_b)


def test_private_room_errors_for_missing_and_busy_code(client: TestClient) -> None:
    token_a, token_b, token_c = (
        register(client, "private_a")["token"],
        register(client, "private_b")["token"],
        register(client, "private_c")["token"],
    )
    ws_a = client.websocket_connect(ws_url(token_a))
    ws_b = client.websocket_connect(ws_url(token_b))
    ws_c = client.websocket_connect(ws_url(token_c))
    a = ws_a.__enter__()
    b = ws_b.__enter__()
    c = ws_c.__enter__()
    try:
        for ws in (a, b, c):
            receive_until(ws, "hello")

        b.send_json({"type": "join_private", "code": "000000"})
        missing = receive_until(b, "error")
        assert missing["message"] == "комнаты с таким номером не существует"

        a.send_json({"type": "create_private_match", "settings": {}})
        code = receive_until(a, "private_room_created")["code"]
        b.send_json({"type": "join_private", "code": code})
        receive_until(a, "match_found")
        receive_until(b, "match_found")

        c.send_json({"type": "join_private", "code": code})
        busy = receive_until(c, "error")
        assert busy["message"] == "в этой комнате уже идёт игра"
    finally:
        close_pair(ws_a, ws_b)
        close_pair(ws_c, ws_c)


def test_private_room_cancel_removes_code(client: TestClient) -> None:
    token_a, token_b = connect_pair(client)
    ws_a = client.websocket_connect(ws_url(token_a))
    ws_b = client.websocket_connect(ws_url(token_b))
    a = ws_a.__enter__()
    b = ws_b.__enter__()
    try:
        receive_until(a, "hello")
        receive_until(b, "hello")
        a.send_json({"type": "create_private_match", "settings": {}})
        code = receive_until(a, "private_room_created")["code"]
        a.send_json({"type": "cancel_search"})
        # Ping гарантирует, что сервер обработал отмену перед попыткой входа.
        a.send_json({"type": "ping"})
        assert receive_until(a, "pong")["type"] == "pong"
        b.send_json({"type": "join_private", "code": code})
        error = receive_until(b, "error")
        assert error["message"] == "комнаты с таким номером не существует"
    finally:
        close_pair(ws_a, ws_b)


def test_finished_game_does_not_notify_opponent_left(client: TestClient) -> None:
    from app import main as main_module

    ws_a, ws_b, a, b, match_a, match_b = start_match(
        client, {"tarot_enabled": False}
    )
    try:
        room = next(iter(main_module.games.values()))
        room.game.game_over = True
        room.game.result = {"winner": "white", "reason": "showdown"}
        side_a = match_a["state"]["you"]
        side_b = match_b["state"]["you"]
        sockets = {side_a: a, side_b: b}

        # Один игрок уходит в лобби и создаёт новый матч — второй не должен
        # получить opponent_left поверх экрана итогов.
        sockets[side_a].send_json({"type": "create_match", "settings": {}})
        receive_until(sockets[side_a], "searching")

        # Следующее сообщение второму игроку должно быть ответом на ping,
        # а не opponent_left от ушедшего соперника.
        sockets[side_b].send_json({"type": "ping"})
        assert sockets[side_b].receive_json()["type"] == "pong"
    finally:
        close_pair(ws_a, ws_b)
