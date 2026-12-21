from __future__ import annotations

import pytest

from app.game import Game, GameError, TAROT_WEIGHTS, UNIQUE_TAROT_IDS
from app.poker import Card
from app.settings import normalize_settings, settings_error
from app.version import SERVER_VERSION, version_text, versions_compatible


def card(rank: int, suit: str = "c") -> Card:
    return Card(f"{suit}_{rank}", rank, suit, "card")


def tarot(tarot_id: str) -> Card:
    return Card(tarot_id, 0, "t", "tarot")


def special(kind: str) -> Card:
    return Card(f"m_{kind}", 0, "s", kind)


def game_with(**settings) -> Game:
    base = {"tarot_enabled": False, "damage_mode": "move"}
    base.update(settings)
    return Game(base)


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


def wall_game(cannon_range: int = 2) -> Game:
    g = game_with(cannon_range=cannon_range, refill_delay=2, castle_hp=5)
    reset_board(g)
    g.pieces["white_king"] = (0, 3)
    g.pieces["black_castle"] = (0, 3) if cannon_range == 3 else (3, 0)
    return g


def special_game(source_kind: str = "protect", **settings) -> Game:
    g = game_with(**settings)
    reset_board(g)
    g.board[g._cell_index((2, 2))] = special(source_kind)
    return g


def test_initial_state_and_public_hands() -> None:
    g = game_with()
    assert len(g.board) == g.board_size * g.board_size
    assert len(g.hands["white"]) == 2
    assert len(g.hands["black"]) == 2
    assert g.pieces["white_king"] == (1, g.board_size - 1)
    assert g.pieces["black_king"] == (1, 0)

    white = g.state_for("white")
    black = g.state_for("black")
    assert white["you"] == "white"
    assert white["hand"] == [c.to_dict() for c in g.hands["white"]]
    assert white["opponent_hand"] == [c.to_dict() for c in g.hands["black"]]
    assert black["opponent_hand"] == [c.to_dict() for c in g.hands["white"]]
    assert white["hands_public"] is True
    assert white["settings"]["board_size"] == 5


def test_card_rank_chess_movement_mapping() -> None:
    g = game_with()
    reset_board(g)
    g.board = [None] * (g.board_size * g.board_size)
    g.pieces = {"white_king": (2, 2)}
    g.walls.clear()
    expected_modes = {
        11: "knight",
        12: "queen",
        13: "bishop",
        14: "rook",
    }
    for rank, mode in expected_modes.items():
        g.board[g._cell_index((2, 2))] = card(rank)
        assert g.movement_mode("white_king") == mode

    # Валет — конь.
    g.board[g._cell_index((2, 2))] = card(11)
    knight_targets = set(g.movement_targets("white_king"))
    assert (1, 0) in knight_targets and (4, 3) in knight_targets
    assert (2, 4) not in knight_targets

    # Дама — ферзь: и прямые, и диагональные направления.
    g.board[g._cell_index((2, 2))] = card(12)
    queen_targets = set(g.movement_targets("white_king"))
    assert (2, 4) in queen_targets and (4, 2) in queen_targets
    assert (4, 4) in queen_targets and (0, 0) in queen_targets

    # Король — слон: только диагонали.
    g.board[g._cell_index((2, 2))] = card(13)
    bishop_targets = set(g.movement_targets("white_king"))
    assert (4, 4) in bishop_targets and (0, 0) in bishop_targets
    assert (2, 4) not in bishop_targets and (4, 2) not in bishop_targets

    # Туз — ладья: только прямые линии.
    g.board[g._cell_index((2, 2))] = card(14)
    rook_targets = set(g.movement_targets("white_king"))
    assert (2, 4) in rook_targets and (4, 2) in rook_targets
    assert (4, 4) not in rook_targets and (0, 0) not in rook_targets


def test_settings_normalization_and_validation() -> None:
    defaults = normalize_settings({})
    assert defaults["board_size"] == 5
    assert defaults["king_hp"] == 2
    assert defaults["tarot_probabilities"] == [37, 10, 3, 0, 0]
    assert defaults["refill_delay"] == 4

    assert normalize_settings({"king_hp": "unlimited"})["king_hp"] is None
    assert normalize_settings({"king_hp": 99})["king_hp"] == 2
    assert normalize_settings({"cannon_range": 4})["cannon_range"] == 2
    assert normalize_settings({"board_size": 6})["board_size"] == 6
    assert normalize_settings({"refill_delay": 0})["refill_delay"] == 1
    assert normalize_settings({"refill_delay": 11})["refill_delay"] == 10
    assert normalize_settings({"tarot_cell_probability": 150})[
        "tarot_cell_probability"
    ] == 100

    inherited = normalize_settings({"tarot_probabilities": [40, 20, 10, 5, 1]})
    assert inherited["tarot_refill_probabilities"] == [40, 20, 10, 5, 1]
    refill = normalize_settings({"tarot_refill_probabilities": [90, 80, 70, 60, 50]})
    assert refill["tarot_refill_probabilities"] == [90, 10, 0, 0, 0]

    assert settings_error(
        normalize_settings(
            {"board_size": 7, "eliminate_count": 2, "protect_count": 2}
        )
    ) != ""
    valid = normalize_settings(
        {"board_size": 7, "eliminate_count": 3, "protect_count": 2}
    )
    assert settings_error(valid) == ""


def test_wall_placement_and_cannon_protection() -> None:
    g = wall_game()

    g._place_wall((2, 2), "vertical")
    assert ("v", 2, 1) in g.walls and ("v", 2, 2) in g.walls
    g.walls.clear()
    g._place_wall((2, 2), "horizontal")
    assert ("h", 1, 2) in g.walls and ("h", 2, 2) in g.walls

    for point, orientation in [
        ((0, 2), "vertical"),
        ((2, 0), "horizontal"),
        ((2, 2), "bad"),
    ]:
        with pytest.raises(GameError):
            g._place_wall(point, orientation)

    g = wall_game(2)
    g.pieces["white_castle"] = (3, 4)
    g.castle_directions["white_castle"] = "nw"
    assert g.protected_cells("white") == {(2, 4), (3, 3), (2, 3)}
    g.walls.add(("h", 3, 4))
    protected = g.protected_cells("white")
    assert (3, 3) not in protected
    assert (2, 3) in protected
    g.walls.add(("v", 3, 4))
    assert (2, 3) not in g.protected_cells("white")

    g = wall_game(3)
    g.pieces["white_castle"] = (2, 2)
    g.pieces["black_castle"] = (3, 0)
    g.castle_directions["white_castle"] = "nw"
    assert len(g.protected_cells("white")) == 8
    g.walls.add(("v", 3, 2))
    protected = g.protected_cells("white")
    assert (3, 2) not in protected
    assert (3, 3) in protected
    g.walls.add(("h", 2, 3))
    assert (3, 3) not in g.protected_cells("white")


def test_vacated_cells_refill_after_teleport_and_death() -> None:
    g = wall_game(2)
    g.tarot_enabled = True
    g.pieces["black_king"] = (1, 0)
    g.pieces["black_castle"] = (3, 0)
    g.board[g._cell_index((1, 0))] = None
    g.current_player = "black"
    g.pending_tarot = {
        "side": "black",
        "effect": "chariot",
        "tarot_id": "tarot_chariot",
    }
    g.apply_tarot_choice("black", {"cell": [4, 3]})
    assert g.pieces["black_king"] == (4, 3)
    assert g.pending_refills.get(g._cell_index((1, 0))) == 1
    g._advance_turn()
    assert g.board[g._cell_index((1, 0))] is not None

    g = wall_game(2)
    g.pieces["black_king"] = (4, 1)
    g.pieces["black_castle"] = (0, 3)
    g.king_hp["black"] = 1
    g.board[g._cell_index((4, 1))] = None
    g._damage_king("black")
    assert g.pieces["black_king"] == (0, 3)
    assert g.pending_refills.get(g._cell_index((4, 1))) == 2
    g._advance_turn()
    assert g.pending_refills.get(g._cell_index((4, 1))) == 1
    g._advance_turn()
    assert g.board[g._cell_index((4, 1))] is not None

    g = wall_game(2)
    g.pieces["black_king"] = (4, 1)
    g.pieces["black_castle"] = (0, 3)
    g.king_hp["black"] = 1
    g.board[g._cell_index((4, 1))] = card(7)
    g._damage_king("black")
    assert g._cell_index((4, 1)) not in g.pending_refills
    assert g.board[g._cell_index((4, 1))] is not None

    g = wall_game(2)
    g.pieces["white_castle"] = (3, 4)
    g.castle_hp["white"] = 1
    g.board[g._cell_index((3, 4))] = None
    g._damage_castle("white")
    assert "white_castle" not in g.pieces
    assert g.pending_refills.get(g._cell_index((3, 4))) == 2
    g._advance_turn()
    g._advance_turn()
    assert g.board[g._cell_index((3, 4))] is not None


def test_protect_and_eliminate_special_cards() -> None:
    g = special_game("protect")
    g.board[g._cell_index((0, 0))] = card(5)
    g.use_special("white", {"cell": [0, 0]})
    assert g._cell_index((0, 0)) in g.board_auras
    assert g.board[g._cell_index((0, 0))].id == "c_5"
    assert g.board[g._cell_index((2, 2))] is None
    assert g.current_player == "black"

    g = special_game("protect")
    g.board[g._cell_index((0, 0))] = card(5)
    g.board_auras.add(g._cell_index((0, 0)))
    with pytest.raises(GameError):
        g.use_special("white", {"cell": [0, 0]})
    with pytest.raises(GameError):
        g.use_special("white", {"cell": [2, 2]})

    g = special_game("eliminate")
    g.community = [card(7), None, None, None, None]
    g.board[g._cell_index((0, 0))] = card(5)
    g.board_auras.add(g._cell_index((0, 0)))
    g.use_special("white", {"cell": [0, 0]})
    assert g._cell_index((0, 0)) not in g.board_auras
    assert g.board[g._cell_index((0, 0))] is not None
    assert g.community[0] is not None
    assert g.board[g._cell_index((2, 2))] is None

    g = special_game("eliminate")
    g.board[g._cell_index((0, 0))] = card(5)
    with pytest.raises(GameError):
        g.use_special("white", {"cell": [0, 0]})
    assert g.board[g._cell_index((0, 0))] is not None
    assert g.board[g._cell_index((2, 2))] is not None
    assert g.current_player == "white"

    g = special_game("eliminate")
    g.community[0] = card(8)
    g.use_special("white", {"slot": 0})
    assert g.community[0] is None
    assert 0 not in g.community_auras

    g = special_game("eliminate")
    g.community[0] = card(8)
    g.community_auras.add(0)
    g.use_special("white", {"slot": 0})
    assert g.community[0] is not None
    assert 0 not in g.community_auras

    g = special_game("eliminate")
    g.board[g._cell_index((0, 0))] = card(5)
    with pytest.raises(GameError):
        g.use_special("white", {"slot": 0, "cell": [0, 0]})

    g = special_game("protect")
    with pytest.raises(GameError):
        g.use_special("white", {"random_field": True})


def test_random_field_elimination_and_refill_modes() -> None:
    g = special_game("eliminate", refill_mode="after_three")
    for row in range(4):
        g.board[g._cell_index((0, row))] = card(5 + row)
    g.board[g._cell_index((0, 4))] = card(9)
    g.board_auras.add(g._cell_index((0, 4)))
    g.use_special("white", {"random_field": True})
    remaining = sum(
        1 for row in range(4) if g.board[g._cell_index((0, row))] is not None
    )
    assert remaining == 1
    assert g.board[g._cell_index((0, 4))] is not None
    assert g._cell_index((0, 4)) in g.board_auras
    assert g.board[g._cell_index((2, 2))] is None
    assert g.current_player == "black"

    g = special_game("eliminate", refill_mode="immediate", refill_delay=1)
    targets = [(0, 0), (0, 1), (0, 2)]
    for index, cell in enumerate(targets):
        g.board[g._cell_index(cell)] = card(5 + index)
    g.use_special("white", {"random_field": True})
    for cell in targets:
        assert g.board[g._cell_index(cell)] is not None

    g = special_game("eliminate", refill_mode="immediate", refill_delay=2)
    targets = [(0, 0), (0, 1), (0, 2)]
    for index, cell in enumerate(targets):
        g.board[g._cell_index(cell)] = card(5 + index)
    g.use_special("white", {"random_field": True})
    for cell in targets:
        assert g.pending_refills.get(g._cell_index(cell)) == 1
    g._advance_turn()
    for cell in targets:
        assert g.board[g._cell_index(cell)] is not None

    g = special_game("eliminate", refill_mode="after_three", refill_delay=1)
    g.community = [card(10), card(11), None, None, None]
    targets = [(0, 0), (0, 1), (0, 2)]
    for index, cell in enumerate(targets):
        g.board[g._cell_index(cell)] = card(5 + index)
    g.use_special("white", {"random_field": True})
    for cell in targets:
        assert g.board[g._cell_index(cell)] is None
    g.community[2] = card(12)
    g._maybe_refill_after_three()
    for cell in targets:
        assert g.board[g._cell_index(cell)] is not None


def test_strength_rejects_hand_target() -> None:
    g = game_with()
    reset_board(g)
    g.hands["white"] = [card(5)]
    g.pending_tarot = {
        "side": "white",
        "effect": "strength",
        "tarot_id": "tarot_strength",
    }
    with pytest.raises(GameError):
        g.apply_tarot_choice("white", {"target": "hand", "index": 0})
    assert g.hands["white"][0].rank == 5
    assert g.pending_tarot is not None


def test_sun_rejects_hand_target() -> None:
    g = game_with()
    reset_board(g)
    g.hands["white"] = [card(5)]
    g.pending_tarot = {
        "side": "white",
        "effect": "sun",
        "tarot_id": "tarot_sun",
    }
    with pytest.raises(GameError):
        g.apply_tarot_choice("white", {"target": "hand", "index": 0})
    assert g.hands["white"][0].rank == 5
    assert g.pending_tarot is not None


@pytest.mark.parametrize("effect", ["star", "moon", "world"])
def test_removed_tarots_have_no_effect(effect: str) -> None:
    g = game_with()
    reset_board(g)
    g.pending_tarot = None
    assert g._apply_tarot_effect("white", f"tarot_{effect}") == "advance"
    assert g.pending_tarot is None


def test_hanged_man_creates_enclosed_2x2_area() -> None:
    g = wall_game(2)
    g.pending_tarot = None
    assert g._apply_tarot_effect("white", "tarot_hanged_man") == "wait"
    assert g.pending_tarot is not None
    assert g.pending_tarot["effect"] == "hanged_man"
    g.current_player = "white"
    g.apply_tarot_choice("white", {"point": [2, 2]})
    assert g.pending_tarot is None
    assert g.walls == {
        ("h", 1, 1), ("h", 2, 1),
        ("h", 1, 3), ("h", 2, 3),
        ("v", 1, 1), ("v", 1, 2),
        ("v", 3, 1), ("v", 3, 2),
    }

    # В углу две стороны совпадают с границей поля — добавляются 2 стенки.
    g = wall_game(2)
    g.current_player = "white"
    g.pending_tarot = {"side": "white", "effect": "hanged_man"}
    g.walls.clear()
    g.apply_tarot_choice("white", {"point": [1, 1]})
    assert g.walls == {
        ("h", 0, 2), ("h", 1, 2),
        ("v", 2, 0), ("v", 2, 1),
    }

    # У края, но не в углу — 3 стенки.
    g = wall_game(2)
    g.current_player = "white"
    g.pending_tarot = {"side": "white", "effect": "hanged_man"}
    g.walls.clear()
    g.apply_tarot_choice("white", {"point": [2, 1]})
    assert g.walls == {
        ("h", 1, 2), ("h", 2, 2),
        ("v", 1, 0), ("v", 1, 1),
        ("v", 3, 0), ("v", 3, 1),
    }

    # Точка на границе поля запрещена: нельзя отделить меньше 4 клеток.
    for bad_point in ([0, 1], [5, 2], [2, 0], [3, 5]):
        g = wall_game(2)
        g.current_player = "white"
        g.pending_tarot = {"side": "white", "effect": "hanged_man"}
        g.walls.clear()
        with pytest.raises(GameError):
            g.apply_tarot_choice("white", {"point": bad_point})
        assert g.walls == set()
        assert g.pending_tarot is not None

    # Существующие стенки могут пересекаться и совпадать с новыми.
    g = wall_game(2)
    g.current_player = "white"
    g.pending_tarot = {"side": "white", "effect": "hanged_man"}
    g.walls = {("v", 2, 2), ("h", 2, 2), ("v", 3, 1)}
    g.apply_tarot_choice("white", {"point": [2, 2]})
    assert ("v", 2, 2) in g.walls and ("h", 2, 2) in g.walls
    assert ("v", 3, 1) in g.walls
    assert len(g.walls) == 10


def test_strength_can_increase_or_decrease() -> None:
    g = game_with()
    reset_board(g)
    g.board[g._cell_index((0, 0))] = card(5)
    g.community[0] = card(8)
    g.pending_tarot = {"side": "white", "effect": "strength"}
    g.apply_tarot_choice(
        "white",
        {"target": "board", "cell": [0, 0], "delta": -1},
    )
    assert g.board[g._cell_index((0, 0))].rank == 4

    g.current_player = "white"
    g.pending_tarot = {"side": "white", "effect": "strength"}
    g.apply_tarot_choice(
        "white",
        {"target": "community", "slot": 0, "delta": 1},
    )
    assert g.community[0].rank == 9


def test_sun_allows_any_suit() -> None:
    g = game_with()
    reset_board(g)
    g.community[0] = card(8, "c")
    g.pending_tarot = {"side": "white", "effect": "sun"}
    g.apply_tarot_choice("white", {"slot": 0, "suit": "s"})
    assert g.community[0].suit == "s"
    assert g.community[0].rank == 8


def test_initial_tarot_sequence_places_one_when_first_roll_succeeds() -> None:
    g = Game(
        {
            "tarot_enabled": True,
            "tarot_probabilities": [100, 0, 0, 0, 0],
            "tarot_refill_probabilities": [100, 0, 0, 0, 0],
        }
    )
    assert sum(1 for c in g.board if c is not None and c.kind == "tarot") == 1


def test_after_three_tarot_sequence_stops_after_failure() -> None:
    g = game_with(refill_mode="after_three", tarot_enabled=True)
    reset_board(g)
    g.board = [None] * (g.board_size * g.board_size)
    g.pieces = {}
    g.community = [card(10), card(11), card(12), None, None]
    g.refill_after_three_done = False
    g.tarot_refill_probabilities = [100, 100, 0, 0, 0]
    g._maybe_refill_after_three()
    tarots = sum(1 for c in g.board if c is not None and c.kind == "tarot")
    assert tarots == 2


def test_tarot_weights_match_new_distribution() -> None:
    assert TAROT_WEIGHTS["tarot_empress"] == 0.6
    assert TAROT_WEIGHTS["tarot_emperor"] == 0.3
    assert TAROT_WEIGHTS["tarot_judgement"] == 0.1
    assert TAROT_WEIGHTS["tarot_strength"] == 10.0
    assert TAROT_WEIGHTS["tarot_sun"] == 10.0
    assert TAROT_WEIGHTS["tarot_tower"] == 14.0
    assert TAROT_WEIGHTS["tarot_chariot"] == 20.0
    assert TAROT_WEIGHTS["tarot_hanged_man"] == 2.0
    assert TAROT_WEIGHTS["tarot_star"] == 0.0
    assert TAROT_WEIGHTS["tarot_moon"] == 0.0
    assert TAROT_WEIGHTS["tarot_world"] == 0.0
    assert sum(TAROT_WEIGHTS.values()) == pytest.approx(100.0)


def test_unique_tarots_are_drawn_once() -> None:
    assert UNIQUE_TAROT_IDS == {
        "tarot_fool",
        "tarot_magician",
        "tarot_empress",
        "tarot_emperor",
        "tarot_justice",
        "tarot_hermit",
        "tarot_judgement",
    }
    g = Game({"tarot_enabled": True})
    g.tarot_deck = [tarot("tarot_fool")]
    g.used_unique_tarots = set()
    first = g._draw_tarot_card()
    assert first is not None and first.id == "tarot_fool"
    assert "tarot_fool" in g.used_unique_tarots
    assert g._draw_tarot_card() is None

    g.tarot_deck = [tarot("tarot_fool"), tarot("tarot_high_priestess")]
    g.used_unique_tarots = {"tarot_fool"}
    for _ in range(50):
        drawn = g._draw_tarot_card()
        assert drawn is not None and drawn.id == "tarot_high_priestess"

    g.board = [None] * (g.board_size * g.board_size)
    g.debug_replace_tarot((0, 0), "tarot_justice")
    assert "tarot_justice" in g.used_unique_tarots
    assert TAROT_WEIGHTS["tarot_justice"] > 0

    g.used_unique_tarots = {"tarot_fool"}
    g.initial_snapshot = g._snapshot_state()
    g.used_unique_tarots.add("tarot_magician")
    g._restore_initial_state()
    assert g.used_unique_tarots == {"tarot_fool"}


def test_no_pieces_draw_and_version_rules() -> None:
    g = game_with()
    reset_board(g)
    g.pieces = {}
    g._advance_turn()
    assert g.game_over
    assert g.result is not None
    assert g.result["winner"] == "draw"
    assert g.result["reason"] == "no_pieces"

    g = game_with()
    reset_board(g)
    g.pieces = {}
    g.skip("white")
    assert g.game_over and g.result["winner"] == "draw"

    assert SERVER_VERSION == "0.9"
    assert versions_compatible("0.9", "0.9.0")
    assert versions_compatible("0.9", "0.9.9")
    assert not versions_compatible("0.9", "0.8.0")
    assert not versions_compatible("0.9", "0.10.0")
    assert not versions_compatible("0.9", "")
    assert "0.9" in version_text("0.9", "0.8.0")
