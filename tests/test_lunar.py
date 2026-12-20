from __future__ import annotations

import pytest

from app.game import Game, GameError
from app.poker import Card
from app.settings import normalize_settings


def card(rank: int, suit: str = "c") -> Card:
    return Card(f"{suit}_{rank}", rank, suit, "card")


def lunar_game(energy: int = 2) -> Game:
    g = Game(
        {
            "tarot_enabled": False,
            "damage_mode": "move",
            "lunar_cards_mode": "hand",
            "lunar_energy": energy,
        }
    )
    g.board = [None] * 25
    g.community = [None, None, None, None, None]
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
    return g


def test_lunar_settings_defaults_and_normalization() -> None:
    defaults = normalize_settings({})
    assert defaults["lunar_cards_mode"] == "deck"
    assert defaults["lunar_energy"] == 4
    assert defaults["damage_mode"] == "action"
    assert defaults["castle_hp"] is None

    hand = normalize_settings({"lunar_cards_mode": "hand", "lunar_energy": 99})
    assert hand["lunar_cards_mode"] == "hand"
    assert hand["lunar_energy"] == 20

    invalid = normalize_settings({"lunar_cards_mode": "bad", "lunar_energy": -5})
    assert invalid["lunar_cards_mode"] == "deck"
    assert invalid["lunar_energy"] == 0


def test_hand_mode_removes_special_cards_from_deck_and_state() -> None:
    g = Game({"tarot_enabled": False, "lunar_cards_mode": "hand", "lunar_energy": 3})
    all_cards = (
        list(g.hands["white"])
        + list(g.hands["black"])
        + [c for c in g.board if c is not None]
        + list(g.deck)
    )
    assert not any(c.kind in ("eliminate", "protect") for c in all_cards)
    state = g.state_for("white")
    assert state["lunar_mode"] == "hand"
    assert state["lunar_energy"] == {"white": 3, "black": 3}


def test_hand_mode_protect_and_eliminate_spend_energy() -> None:
    g = lunar_game(2)
    g.board[g._cell_index((0, 0))] = card(5)

    g.use_special("white", {"kind": "protect", "cell": [0, 0]})
    assert g._cell_index((0, 0)) in g.board_auras
    assert g.lunar_energy["white"] == 1
    assert g.lunar_energy["black"] == 2
    assert g.current_player == "black"

    g.current_player = "white"
    g.use_special("white", {"kind": "eliminate", "cell": [0, 0]})
    assert g._cell_index((0, 0)) not in g.board_auras
    assert g.board[g._cell_index((0, 0))] is not None
    assert g.lunar_energy["white"] == 0
    assert g.current_player == "black"

    g.current_player = "white"
    with pytest.raises(GameError):
        g.use_special("white", {"kind": "protect", "cell": [0, 0]})
    assert g.lunar_energy["white"] == 0


def test_hand_mode_invalid_target_does_not_spend_energy() -> None:
    g = lunar_game(2)
    g.board[g._cell_index((0, 0))] = card(5)
    g.board_auras.add(g._cell_index((0, 0)))
    with pytest.raises(GameError):
        g.use_special("white", {"kind": "protect", "cell": [0, 0]})
    assert g.lunar_energy["white"] == 2
    assert g.current_player == "white"


def test_hand_mode_random_field_requires_kind() -> None:
    g = lunar_game(1)
    g.board[g._cell_index((0, 0))] = card(5)
    with pytest.raises(GameError):
        g.use_special("white", {"random_field": True})
    assert g.lunar_energy["white"] == 1

    g.use_special("white", {"kind": "eliminate", "random_field": True})
    assert g.lunar_energy["white"] == 0
    assert g.board[g._cell_index((0, 0))] is None


def test_hand_mode_eliminate_community_and_energy_action_check() -> None:
    g = lunar_game(1)
    g.community[0] = card(8)
    assert g.has_any_action("white")
    g.use_special("white", {"kind": "eliminate", "slot": 0})
    assert g.community[0] is None
    assert g.lunar_energy["white"] == 0

    g = lunar_game(1)
    g.community[0] = card(8)
    g.current_player = "white"
    g.use_special("white", {"kind": "protect", "slot": 0})
    assert 0 in g.community_auras
    assert g.lunar_energy["white"] == 0


def test_deck_mode_still_has_special_cards() -> None:
    g = Game({"tarot_enabled": False, "lunar_cards_mode": "deck", "lunar_energy": 0})
    all_cards = (
        list(g.hands["white"])
        + list(g.hands["black"])
        + [c for c in g.board if c is not None]
        + list(g.deck)
    )
    assert sum(1 for c in all_cards if c.kind == "eliminate") == 8
    assert sum(1 for c in all_cards if c.kind == "protect") == 8
