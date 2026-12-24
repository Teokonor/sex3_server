from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app import replays
from app.db import SessionLocal
from app.game import Game, GameError
from app.models import User
from app.poker import Card
from tests.conftest import register, ws_url
from tests.test_ws import close_pair, connect_pair, receive_until, start_match


def card(rank: int, suit: str = "c") -> Card:
    return Card(f"{suit}_{rank}", rank, suit, "card")


def tarot(tarot_id: str) -> Card:
    return Card(tarot_id, 0, "t", "tarot")


def reset_board(g: Game) -> None:
    g.board = [None] * (g.board_size * g.board_size)
    g.community = [None] * g.community_slots
    g.pieces = {
        "white_king": (2, 2),
        "white_castle": (3, 4),
        "black_king": (1, 0),
        "black_castle": (3, 0),
    }
    g.castle_directions = {"white_castle": "nw", "black_castle": "sw"}
    g.current_player = "white"
    g.game_over = False
    g.result = None
    g.clock_remaining = {"white": 180.0, "black": 180.0}
    g.clock_move_counts = {"white": 0, "black": 0}
    g.clock_last_tick = 0.0
    g.pending_refills = {}
    g.board_auras = set()
    g.community_auras = set()
    g.walls = set()
    g.move_log = []


def test_high_priestess_refills_with_tarot_by_start_probabilities() -> None:
    g = Game(
        {
            "tarot_enabled": True,
            "tarot_spawn_mode": "count",
            "tarot_probabilities": [100, 0, 0, 0, 0],
            "refill_mode": "immediate",
        }
    )
    reset_board(g)
    g.tarot_deck = [
        Card("tarot_strength", 0, "t", "tarot"),
        Card("tarot_star", 0, "t", "tarot"),
    ]
    g.used_unique_tarots = set()
    g.board[g._cell_index((0, 0))] = card(5)
    g.pending_refills[g._cell_index((0, 0))] = 3
    g.board_auras.add(g._cell_index((0, 0)))

    assert g._apply_tarot_effect("white", "tarot_high_priestess") == "advance"

    tarots_on_board = [
        c for c in g.board if c is not None and c.kind == "tarot"
    ]
    assert len(tarots_on_board) == 1
    assert g.pending_refills == {}
    assert g.board_auras == set()
    # Обычная карта ушла в сброс; клетки под фигурами остались пустыми.
    assert any(c.id == "c_5" for c in g.discard)
    for cell in g.pieces.values():
        assert g.board[g._cell_index(cell)] is None
    assert sum(1 for c in g.board if c is not None) == 21


def test_magician_respawns_tarot_and_keeps_timer() -> None:
    g = Game(
        {
            "tarot_enabled": True,
            "tarot_spawn_mode": "per_cell",
            "tarot_cell_probability": 100,
            "hand_mode": "draw",
            "draw_choice_count": 6,
            "clock_start": 300,
        }
    )
    assert any(c is not None and c.kind == "tarot" for c in g.board)
    g._finalize_draw_selection()
    g.clock_remaining = {"white": 123.0, "black": 77.0}
    g.clock_move_counts = {"white": 4, "black": 6}
    g.clock_last_tick = 0.0

    assert g._apply_tarot_effect("white", "tarot_magician") == "reset"
    assert g.phase == "draw"
    assert g.draw_remaining == 60.0
    assert g.clock_remaining == {"white": 123.0, "black": 77.0}
    assert g.clock_move_counts == {"white": 4, "black": 6}
    assert any(c is not None and c.kind == "tarot" for c in g.board)


def test_hierophant_restores_initial_timer() -> None:
    g = Game({"tarot_enabled": False, "clock_start": 180})
    reset_board(g)
    g.clock_remaining = {"white": 50.0, "black": 40.0}
    g.clock_move_counts = {"white": 2, "black": 1}
    assert g._apply_tarot_effect("white", "tarot_hierophant") == "reset"
    assert g.clock_remaining == g.initial_snapshot["clock_remaining"]
    assert g.clock_move_counts == g.initial_snapshot["clock_move_counts"]


def test_wheel_cannot_take_shielded_board_card() -> None:
    g = Game({"tarot_enabled": True, "damage_mode": "action"})
    reset_board(g)
    g.current_player = "white"
    g.hands["white"] = [card(9, "h")]
    shielded_cell = (0, 0)
    shielded_index = g._cell_index(shielded_cell)
    g.board[shielded_index] = card(7, "c")
    g.board_auras.add(shielded_index)
    g.pending_tarot = {"side": "white", "effect": "wheel", "tarot_id": "tarot_wheel"}
    with pytest.raises(GameError):
        g.apply_tarot_choice("white", {"index": 0, "cell": [0, 0]})
    assert g.board[shielded_index].id == "c_7"
    assert g.hands["white"][0].id == "h_9"
    assert g.pending_tarot is not None

    # Без щита обмен работает.
    g.board_auras.discard(shielded_index)
    g.apply_tarot_choice("white", {"index": 0, "cell": [0, 0]})
    assert g.board[shielded_index].id == "h_9"
    assert g.hands["white"][0].id == "c_7"

    # Если все обычные карты на поле под щитами, Wheel неиграбельна.
    reset_board(g)
    idx = g._cell_index((0, 0))
    g.board[idx] = card(8)
    g.board_auras.add(idx)
    assert g._apply_tarot_effect("white", "tarot_wheel") == "advance"


def test_tarot_effect_resolves_before_cannon_damage() -> None:
    g = Game({"tarot_enabled": True, "damage_mode": "action"})
    reset_board(g)
    # Чёрная пушка (3,0) смотрит на юго-запад: (2,1) под ударом.
    king_cell = (2, 1)
    assert king_cell in g.protected_cells("black")
    g.pieces["white_king"] = king_cell
    g.king_hp["white"] = 1
    g.board[g._cell_index(king_cell)] = tarot("tarot_strength")

    g.collect("white")

    assert "white_king" in g.pieces
    assert g.king_hp["white"] == 1
    assert g.board[g._cell_index(king_cell)] is None
    assert g.current_player == "black"
    assert g.move_log[-1]["kind"] == "up"


def test_deferred_tarot_damage_applies_after_choice() -> None:
    g = Game({"tarot_enabled": True, "damage_mode": "action"})
    reset_board(g)
    king_cell = (2, 1)
    assert king_cell in g.protected_cells("black")
    g.pieces["white_king"] = king_cell
    g.king_hp["white"] = 2
    g.board[g._cell_index(king_cell)] = tarot("tarot_sun")
    # The Sun требует выбора масти; урон должен ждать завершения выбора.
    g.community[0] = card(5, "c")
    g.collect("white")
    assert g.king_hp["white"] == 2
    assert g.pending_tarot is not None
    assert g.pending_tarot["effect"] == "sun"
    g.apply_tarot_choice("white", {"slot": 0, "suit": "h"})
    assert g.king_hp["white"] == 1
    assert g.current_player == "black"


def test_tower_wall_is_strictly_two_cells_and_rejects_border_centers() -> None:
    g = Game({"tarot_enabled": True, "board_size": 5})
    reset_board(g)
    for point in ([0, 1], [1, 0], [5, 2], [2, 5]):
        g.pending_tarot = {"side": "white", "effect": "tower"}
        with pytest.raises(GameError):
            g.apply_tarot_choice(
                "white", {"point": point, "orientation": "vertical"}
            )
    for orientation in ("vertical", "horizontal"):
        g.walls = set()
        g.current_player = "white"
        g.pending_tarot = {"side": "white", "effect": "tower"}
        g.apply_tarot_choice(
            "white", {"point": [2, 2], "orientation": orientation}
        )
        assert len(g.walls) == 2


def test_pat_draw_when_king_has_no_actions() -> None:
    g = Game({"tarot_enabled": False, "lunar_cards_mode": "deck"})
    reset_board(g)
    g.pieces = {"white_king": (0, 0), "black_king": (4, 4)}
    g.board[g._cell_index((0, 0))] = None
    # Король белых заперт в углу стенками и не может ни ходить, ни брать карту.
    g.walls = {("h", 0, 1), ("v", 1, 0), ("h", 1, 1)}
    assert g.movement_targets("white_king") == []
    assert g.has_any_action("white") is False
    g.current_player = "black"
    g._advance_turn()
    assert g.game_over
    assert g.result is not None
    assert g.result["winner"] == "draw"
    assert g.result["reason"] == "stalemate"
    assert not hasattr(g, "skip")


def test_without_pieces_opponent_continues_alone() -> None:
    g = Game({"tarot_enabled": False})
    reset_board(g)
    g.pieces.pop("black_king")
    g.pieces.pop("black_castle")
    g.current_player = "white"
    g._advance_turn()
    assert not g.game_over
    assert g.current_player == "white"


def test_move_log_records_moves_rotations_and_card_actions() -> None:
    g = Game({"tarot_enabled": True})
    reset_board(g)
    g.board[g._cell_index((2, 2))] = card(5)
    g.move("white", "white_king", (2, 1))
    assert g.move_log[-1] == {
        "side": "white",
        "piece": "king",
        "kind": "move",
        "text": "C3-C4",
    }
    g.current_player = "black"
    g.rotate("black", 1)
    assert g.move_log[-1]["piece"] == "castle"
    assert g.move_log[-1]["kind"] == "rotate"
    g.current_player = "white"
    g.pieces["white_king"] = (2, 2)
    g.board[g._cell_index((2, 2))] = card(6)
    g.collect("white")
    assert g.move_log[-1]["kind"] == "up"
    assert g.state_for("white")["move_log"] == g.move_log
    # Hierophant возвращает журнал к начальному состоянию.
    g._apply_tarot_effect("white", "tarot_hierophant")
    assert g.move_log == []


def test_state_exposes_deck_and_discard_contents() -> None:
    g = Game({"tarot_enabled": True})
    reset_board(g)
    g.deck = [card(5, "s"), card(14, "h"), tarot("tarot_strength")]
    g.discard = [card(2, "d"), Card("m_1", 0, "m", "eliminate")]
    state = g.state_for("white")
    assert [c["id"] for c in state["deck_cards"]] == ["s_5", "h_14"]
    assert [c["id"] for c in state["discard_cards"]] == ["d_2", "m_1"]
    assert state["deck_count"] == 3
    assert state["discard_count"] == 2


# ---------------------------------------------------------------------------
# WebSocket: переподключение, active_match, пересчёт лидеров
# ---------------------------------------------------------------------------


def test_ws_disconnect_keeps_match_and_reconnect_returns_state(
    client: TestClient,
) -> None:
    token_a, token_b = connect_pair(client)
    ws_a = client.websocket_connect(ws_url(token_a))
    ws_b = client.websocket_connect(ws_url(token_b))
    a = ws_a.__enter__()
    b = ws_b.__enter__()
    try:
        receive_until(a, "hello")
        receive_until(b, "hello")
        a.send_json({"type": "create_match", "settings": {"tarot_enabled": False}})
        receive_until(a, "searching")
        b.send_json({"type": "find_match"})
        match_a = receive_until(a, "match_found")
        match_b = receive_until(b, "match_found")
        side_a = match_a["state"]["you"]
        side_b = match_b["state"]["you"]
        sockets = {side_a: a, side_b: b}

        # Игрок A пропадает: матч жив, соперник не получает opponent_left.
        ws_a.__exit__(None, None, None)
        sockets.pop(side_a)
        sockets[side_b].send_json({"type": "ping"})
        assert receive_until(sockets[side_b], "pong")["type"] == "pong"

        # A переподключается по тому же токену и возвращается в матч.
        ws_a2 = client.websocket_connect(ws_url(token_a))
        a2 = ws_a2.__enter__()
        try:
            receive_until(a2, "hello")
            reconnected = receive_until(a2, "reconnected")
            assert reconnected["state"]["you"] == side_a
            assert reconnected["state"]["game_over"] is False
            mover = a2 if side_a == "white" else b
            mover.send_json({"type": "action", "action": "rotate", "step": 1})
            state = receive_until(mover, "state")["state"]
            assert state["current_player"] == "black"
            assert state["move_log"][-1]["kind"] == "rotate"
        finally:
            ws_a2.__exit__(None, None, None)
        ws_b.__exit__(None, None, None)
    except Exception:
        try:
            ws_a.__exit__(None, None, None)
        except Exception:
            pass
        close_pair(ws_b, ws_b)


def test_active_match_endpoint_and_finished_result_survive_reconnect(
    client: TestClient,
) -> None:
    first = register(client, "active_a")
    second = register(client, "active_b")
    ws_a = client.websocket_connect(ws_url(first["token"]))
    ws_b = client.websocket_connect(ws_url(second["token"]))
    a = ws_a.__enter__()
    b = ws_b.__enter__()
    try:
        receive_until(a, "hello")
        receive_until(b, "hello")
        a.send_json({"type": "create_match", "settings": {"tarot_enabled": False}})
        receive_until(a, "searching")
        b.send_json({"type": "find_match"})
        match_a = receive_until(a, "match_found")
        match_b = receive_until(b, "match_found")
        side_a = match_a["state"]["you"]
        side_b = match_b["state"]["you"]

        # Пока оба на связи, active_match находит матч.
        active = client.get(
            "/auth/active_match",
            headers={"Authorization": f"Bearer {first['token']}"},
        )
        assert active.status_code == 200
        payload = active.json()
        assert payload["active"] is True
        assert payload["state"]["you"] == side_a

        # A отключается; B сдаётся — результат сохраняется для A.
        ws_a.__exit__(None, None, None)
        sockets_b = b
        sockets_b.send_json({"type": "resign"})
        resigned = receive_until(sockets_b, "resigned")
        assert "rating" in resigned

        active_after = client.get(
            "/auth/active_match",
            headers={"Authorization": f"Bearer {first['token']}"},
        )
        assert active_after.status_code == 200
        payload_after = active_after.json()
        assert payload_after["active"] is True
        state = payload_after["state"]
        assert state["game_over"] is True
        assert state["result"]["winner"] == side_a

        # Переподключение A сразу даёт финальное состояние.
        ws_a2 = client.websocket_connect(ws_url(first["token"]))
        a2 = ws_a2.__enter__()
        try:
            receive_until(a2, "hello")
            reconnected = receive_until(a2, "reconnected")
            assert reconnected["state"]["game_over"] is True
            assert reconnected["state"]["result"]["winner"] == side_a
        finally:
            ws_a2.__exit__(None, None, None)
        ws_b.__exit__(None, None, None)
    except Exception:
        try:
            ws_a.__exit__(None, None, None)
        except Exception:
            pass
        close_pair(ws_b, ws_b)


def test_ws_active_game_leave_is_rejected_until_resign(client: TestClient) -> None:
    ws_a, ws_b, a, b, match_a, match_b = start_match(
        client, {"tarot_enabled": False}
    )
    try:
        a.send_json({"type": "create_match", "settings": {"tarot_enabled": False}})
        error = receive_until(a, "error")
        assert "Сдаться" in error["message"]
    finally:
        close_pair(ws_a, ws_b)


def test_leaderboard_recalculate_rebuilds_stats_from_replays_without_elo(
    client: TestClient,
) -> None:
    low = register(client, "recalc_low")
    high = register(client, "recalc_high")
    with SessionLocal() as db:
        for user, rating in ((db.get(User, low["user"]["id"]), 1300), (db.get(User, high["user"]["id"]), 1500)):
            assert user is not None
            user.rating = rating
            user.wins = 99
            user.draws = 99
            user.losses = 99
        db.commit()

    replays.REPLAY_DIR.mkdir(parents=True, exist_ok=True)
    folder = replays.REPLAY_DIR / "2025" / "01" / "02"
    folder.mkdir(parents=True, exist_ok=True)
    samples = [
        {"white": "recalc_low", "black": "recalc_high", "result": {"winner": "white"}},
        {"white": "recalc_low", "black": "recalc_high", "result": {"winner": "black"}},
        {"white": "recalc_low", "black": "recalc_high", "result": {"winner": "draw"}},
        {"white": "recalc_low", "black": "other_player", "result": {"winner": "white"}},
    ]
    import json

    for index, sample in enumerate(samples):
        (folder / f"replay_{index}.json").write_text(
            json.dumps(sample), encoding="utf-8"
        )

    response = client.post("/leaderboard/recalculate")
    assert response.status_code == 200
    payload = response.json()
    by_name = {item["username"]: item for item in payload["players"]}
    assert by_name["recalc_low"]["wins"] == 2
    assert by_name["recalc_low"]["draws"] == 1
    assert by_name["recalc_low"]["losses"] == 1
    assert by_name["recalc_high"]["wins"] == 1
    assert by_name["recalc_high"]["draws"] == 1
    assert by_name["recalc_high"]["losses"] == 1
    # Elo не меняется.
    assert by_name["recalc_low"]["rating"] == 1300
    assert by_name["recalc_high"]["rating"] == 1500

    import shutil

    shutil.rmtree(folder.parent.parent, ignore_errors=True)
