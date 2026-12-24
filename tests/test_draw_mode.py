from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app import replays
from app.game import Game, GameError
from app.poker import Card
from app.settings import normalize_settings
from tests.conftest import register, ws_url
from tests.test_ws import close_pair, connect_pair, receive_until, start_match


def draw_game(count: int = 4) -> Game:
    return Game(
        {
            "tarot_enabled": False,
            "hand_mode": "draw",
            "draw_choice_count": count,
        }
    )


def test_draw_settings_defaults_and_normalization() -> None:
    defaults = normalize_settings({})
    assert defaults["hand_mode"] == "holdem"
    assert defaults["draw_choice_count"] == 6

    draw = normalize_settings({"hand_mode": "draw", "draw_choice_count": 6})
    assert draw["hand_mode"] == "draw"
    assert draw["draw_choice_count"] == 6

    invalid = normalize_settings({"hand_mode": "bad", "draw_choice_count": 99})
    assert invalid["hand_mode"] == "holdem"
    assert invalid["draw_choice_count"] == 6


def test_holdem_keeps_old_deal_and_play_phase() -> None:
    g = Game({"tarot_enabled": False})
    assert g.phase == "play"
    assert g.hand_mode == "holdem"
    assert len(g.hands["white"]) == 2
    assert len(g.hands["black"]) == 2
    assert g.draw_options == {"white": [], "black": []}
    state = g.state_for("white")
    assert state["phase"] == "play"
    assert state["hand_mode"] == "holdem"
    assert "draw_selected_by_side" not in state


def test_draw_phase_deals_options_and_hides_opponent_selection() -> None:
    g = draw_game(4)
    assert g.phase == "draw"
    assert g.hands["white"] == [] and g.hands["black"] == []
    assert len(g.draw_options["white"]) == 4
    assert len(g.draw_options["black"]) == 4
    assert g.draw_remaining == 60.0

    g.draw_toggle("white", 1)
    white = g.state_for("white")
    black = g.state_for("black")
    assert white["phase"] == "draw"
    assert white["hand"] == []
    assert len(white["draw_options"]["white"]) == 4
    assert len(white["draw_options"]["black"]) == 4
    assert white["draw_selected"] == [1]
    assert black["draw_selected"] == []
    assert "draw_selected_by_side" not in white
    assert "draw_selected_by_side" not in black

    replay_white = g.state_for("white", replay=True)
    replay_black = g.state_for("black", replay=True)
    assert replay_white["draw_selected_by_side"]["white"] == [1]
    assert replay_white["draw_selected_by_side"]["black"] == []
    assert replay_black["draw_selected"] == []
    assert replay_black["draw_selected_by_side"]["white"] == [1]


def test_draw_selection_toggle_limit_and_confirm() -> None:
    g = draw_game(3)
    white_options = list(g.draw_options["white"])
    black_options = list(g.draw_options["black"])

    g.draw_toggle("white", 0)
    g.draw_toggle("white", 1)
    with pytest.raises(GameError):
        g.draw_toggle("white", 2)
    g.draw_toggle("white", 0)
    assert g.draw_selected["white"] == [1]
    with pytest.raises(GameError):
        g.draw_confirm("white")

    g.draw_toggle("white", 0)
    assert g.draw_selected["white"] == [1, 0]
    g.draw_confirm("white")
    assert g.draw_confirmed["white"] is True
    assert g.phase == "draw"
    with pytest.raises(GameError):
        g.draw_toggle("white", 2)

    g.draw_toggle("black", 2)
    g.draw_toggle("black", 0)
    g.draw_confirm("black")
    assert g.phase == "play"
    assert g.hands["white"] == [white_options[1], white_options[0]]
    assert g.hands["black"] == [black_options[2], black_options[0]]
    discarded_ids = {card.id for card in g.discard}
    assert discarded_ids == {
        white_options[2].id,
        black_options[1].id,
    }
    assert g.initial_snapshot["phase"] == "draw"
    assert len(g.initial_snapshot["draw_options"]["white"]) == 3
    final = g.state_for("white")
    assert final["phase"] == "play"
    assert final["draw_options"] == {"white": [], "black": []}
    assert len(final["hand"]) == 2


def test_draw_timeout_autofills_one_or_two_cards() -> None:
    g = draw_game(4)
    picked = g.draw_options["white"][2]
    white_all = [card.id for card in g.draw_options["white"]]
    black_all = [card.id for card in g.draw_options["black"]]
    g.draw_toggle("white", 2)
    g._finalize_draw_selection()
    assert g.phase == "play"
    assert len(g.hands["white"]) == 2
    assert g.hands["white"][0].id == picked.id
    assert g.hands["white"][1].id in set(white_all) - {picked.id}
    assert len({card.id for card in g.hands["white"]}) == 2
    assert len(g.hands["black"]) == 2
    assert {card.id for card in g.hands["black"]} <= set(black_all)
    assert len({card.id for card in g.hands["black"]}) == 2
    assert len(g.discard) == 4

    g2 = draw_game(4)
    g2._finalize_draw_selection()
    assert len(g2.hands["white"]) == 2
    assert len(g2.hands["black"]) == 2
    assert len({card.id for card in g2.hands["white"]}) == 2
    assert len({card.id for card in g2.hands["black"]}) == 2
    assert g2.phase == "play"


def test_draw_timer_expires_after_one_minute() -> None:
    g = draw_game(4)
    g.clock_last_tick = time.monotonic() - 61.0
    assert g._sync_draw_timer() is True
    assert g.draw_remaining == 0.0
    assert g.sync_clock() is False
    g._finalize_draw_selection()
    assert g.phase == "play"
    assert len(g.hands["white"]) == 2


def test_ws_draw_actions_and_replay_states(client: TestClient) -> None:
    ws_a, ws_b, a, b, match_a, match_b = start_match(
        client,
        {
            "tarot_enabled": False,
            "hand_mode": "draw",
            "draw_choice_count": 3,
        },
    )
    try:
        side_a = match_a["state"]["you"]
        side_b = match_b["state"]["you"]
        sockets = {side_a: a, side_b: b}
        assert match_a["state"]["phase"] == "draw"
        assert match_b["state"]["phase"] == "draw"
        assert len(match_a["state"]["draw_options"][side_a]) == 3
        assert len(match_b["state"]["draw_options"][side_b]) == 3
        assert match_a["state"]["hand"] == []
        assert match_b["state"]["hand"] == []

        room = next(iter(main_module.games.values()))
        assert room.initial_state["phase"] == "draw"
        assert len(room.initial_state["draw_options"][side_a]) == 3
        assert room.initial_state["draw_selected_by_side"] == {
            "white": [],
            "black": [],
        }

        def receive_states() -> dict[str, dict]:
            return {
                side: receive_until(ws, "state")["state"]
                for side, ws in sockets.items()
            }

        sockets[side_a].send_json(
            {"type": "action", "action": "draw_toggle", "index": 0}
        )
        states = receive_states()
        assert states[side_a]["draw_selected"] == [0]
        assert states[side_b]["draw_selected"] == []
        assert "draw_selected_by_side" not in states[side_a]
        assert states[side_a]["draw_confirmed"] is False

        sockets[side_a].send_json(
            {"type": "action", "action": "draw_toggle", "index": 1}
        )
        states = receive_states()
        assert states[side_a]["draw_selected"] == [0, 1]

        sockets[side_a].send_json(
            {"type": "action", "action": "draw_toggle", "index": 2}
        )
        error = receive_until(sockets[side_a], "error")
        assert "не более двух" in error["message"]

        sockets[side_a].send_json({"type": "action", "action": "draw_confirm"})
        states = receive_states()
        assert states[side_a]["draw_confirmed"] is True
        assert states[side_b]["draw_confirmed"] is False
        assert states[side_a]["phase"] == "draw"

        sockets[side_b].send_json(
            {"type": "action", "action": "draw_toggle", "index": 0}
        )
        receive_states()
        sockets[side_b].send_json(
            {"type": "action", "action": "draw_toggle", "index": 2}
        )
        receive_states()
        sockets[side_b].send_json({"type": "action", "action": "draw_confirm"})
        final_states = receive_states()
        for side in (side_a, side_b):
            assert final_states[side]["phase"] == "play"
            assert len(final_states[side]["hand"]) == 2
            assert final_states[side]["discard_count"] == 2
            assert final_states[side]["draw_options"] == {
                "white": [],
                "black": [],
            }

        event_states = [event["state"] for event in room.events]
        assert len(event_states) == 6
        assert event_states[0]["phase"] == "draw"
        assert event_states[0]["draw_selected_by_side"][side_a] == [0]
        assert event_states[1]["draw_selected_by_side"][side_a] == [0, 1]
        assert event_states[2]["draw_confirmed_by_side"][side_a] is True
        assert event_states[-1]["phase"] == "play"
        assert len(event_states[-1]["hand"]) == 2

        replay_dir = replays.REPLAY_DIR
        before = {
            path
            for path in replay_dir.rglob("*.json")
            if path.name != "index.json"
        }
        sockets[side_a].send_json({"type": "resign"})
        receive_until(sockets[side_a], "resigned")
        receive_until(sockets[side_b], "state")
        new_files = {
            path
            for path in replay_dir.rglob("*.json")
            if path.name != "index.json"
        } - before
        assert len(new_files) == 1
        replay_payload = json.loads(
            next(iter(new_files)).read_text(encoding="utf-8")
        )
        assert replay_payload["initial_state"]["phase"] == "draw"
        replay_states = replay_payload["states"]
        assert any(
            state.get("phase") == "draw"
            and state.get("draw_selected_by_side", {}).get(side_a) == [0, 1]
            for state in replay_states
        )
        assert replay_states[-1]["phase"] == "play"
        assert "дро" in replay_payload["rules_text"].lower()
    finally:
        close_pair(ws_a, ws_b)


def test_ws_magician_and_hierophant_restart_draw_and_replay(
    client: TestClient,
) -> None:
    ws_a, ws_b, a, b, match_a, match_b = start_match(
        client,
        {
            "tarot_enabled": False,
            "hand_mode": "draw",
            "draw_choice_count": 3,
        },
    )
    try:
        side_a = match_a["state"]["you"]
        side_b = match_b["state"]["you"]
        sockets = {side_a: a, side_b: b}
        room = next(iter(main_module.games.values()))
        original_options = {
            side: [card.id for card in room.game.draw_options[side]]
            for side in ("white", "black")
        }

        def receive_states() -> dict[str, dict]:
            return {
                side: receive_until(ws, "state")["state"]
                for side, ws in sockets.items()
            }

        # Маг начинает игру с нуля и снова открывает фазу выбора карт.
        room.game._finalize_draw_selection()
        room.game.current_player = side_a
        king_cell = room.game.pieces[f"{side_a}_king"]
        room.game.board[room.game._cell_index(king_cell)] = Card(
            "tarot_magician", 0, "t", "tarot"
        )
        sockets[side_a].send_json({"type": "action", "action": "collect"})
        states = receive_states()
        for side in (side_a, side_b):
            assert states[side]["phase"] == "draw"
            assert states[side]["hand"] == []
            assert len(states[side]["draw_options"][side]) == 3

        # Иерофант после мага возвращает первую раздачу, а не раздачу мага.
        room.game._finalize_draw_selection()
        room.game.current_player = side_a
        king_cell = room.game.pieces[f"{side_a}_king"]
        room.game.board[room.game._cell_index(king_cell)] = Card(
            "tarot_hierophant", 0, "t", "tarot"
        )
        sockets[side_a].send_json({"type": "action", "action": "collect"})
        states = receive_states()
        for side in (side_a, side_b):
            assert states[side]["phase"] == "draw"
            assert [
                card["id"] for card in states[side]["draw_options"][side]
            ] == original_options[side]

        assert len(room.events) == 2
        assert room.events[0]["action"] == "collect"
        assert room.events[0]["state"]["phase"] == "draw"
        assert room.events[1]["state"]["phase"] == "draw"
        assert [
            card["id"]
            for card in room.events[1]["state"]["draw_options"][side_a]
        ] == original_options[side_a]

        # История матча не сбрасывается: в повторе видны оба применения и фазы выбора.
        replay_dir = replays.REPLAY_DIR
        before = {
            path
            for path in replay_dir.rglob("*.json")
            if path.name != "index.json"
        }
        sockets[side_a].send_json({"type": "resign"})
        receive_until(sockets[side_a], "resigned")
        receive_until(sockets[side_b], "state")
        new_files = {
            path
            for path in replay_dir.rglob("*.json")
            if path.name != "index.json"
        } - before
        assert len(new_files) == 1
        replay_payload = json.loads(
            next(iter(new_files)).read_text(encoding="utf-8")
        )
        assert replay_payload["initial_state"]["phase"] == "draw"
        assert len(replay_payload["events"]) == 3
        replay_states = replay_payload["states"]
        assert replay_states[0]["phase"] == "draw"
        assert replay_states[1]["phase"] == "draw"
        assert replay_states[2]["phase"] == "draw"
        assert [
            card["id"] for card in replay_states[2]["draw_options"][side_a]
        ] == original_options[side_a]
        assert replay_states[-1]["phase"] == "draw"
    finally:
        close_pair(ws_a, ws_b)
