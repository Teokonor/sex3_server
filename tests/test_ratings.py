from __future__ import annotations

from fastapi.testclient import TestClient

from app import main as main_module
from app.db import SessionLocal
from app.game import Game
from app.models import User
from tests.conftest import register


def _session(user_id: str, side: str):
    return main_module.ClientSession(websocket=None, side=side, user_id=user_id)


def _room(white_id: str, black_id: str, winner: str):
    game = Game({"tarot_enabled": False})
    game.result = {"winner": winner}
    return main_module.GameRoom(
        room_id="test_room",
        game=game,
        sessions={
            "white": _session(white_id, "white"),
            "black": _session(black_id, "black"),
        },
    )


def test_room_ratings_updates_wins_and_losses(client: TestClient) -> None:
    white = register(client, "stats_white")["user"]
    black = register(client, "stats_black")["user"]

    main_module._apply_room_ratings(_room(white["id"], black["id"], "white"))

    with SessionLocal() as db:
        white_user = db.get(User, white["id"])
        black_user = db.get(User, black["id"])
        assert white_user is not None and black_user is not None
        assert (white_user.wins, white_user.draws, white_user.losses) == (1, 0, 0)
        assert (black_user.wins, black_user.draws, black_user.losses) == (0, 0, 1)


def test_room_ratings_counts_draws(client: TestClient) -> None:
    white = register(client, "draw_white")["user"]
    black = register(client, "draw_black")["user"]

    main_module._apply_room_ratings(_room(white["id"], black["id"], "draw"))

    with SessionLocal() as db:
        white_user = db.get(User, white["id"])
        black_user = db.get(User, black["id"])
        assert white_user is not None and black_user is not None
        assert (white_user.wins, white_user.draws, white_user.losses) == (0, 1, 0)
        assert (black_user.wins, black_user.draws, black_user.losses) == (0, 1, 0)
