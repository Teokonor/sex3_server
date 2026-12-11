from __future__ import annotations

import random
import time
from typing import Iterable

from .poker import (
    Card,
    best_hand,
    compare_scores,
    is_decided_by_kicker,
)

BOARD_SIZE = 5
BOARD_SIZE_OPTIONS = (5, 6, 7)
CANNON_RANGE_OPTIONS = (2, 3)
SPECIAL_COUNT_MAX = 15
HANDS_PUBLIC = True  # Руки открыты. Логика итоговых комбинаций от этого не зависит.

# Настройки партии. Новые варианты правил добавляются сюда и в normalize_settings().
DEFAULT_SETTINGS = {
    "refill_mode": "immediate",
    "refill_delay": 1,
    "king_hp": 2,
    "castle_hp": 5,
    "damage_mode": "move",
    "tarot_enabled": True,
    "board_size": 5,
    "community_slots": 5,
    "cannon_range": 2,
    "eliminate_count": 8,
    "protect_count": 8,
    "tarot_probabilities": [30, 10, 3, 0, 0],
    "tarot_refill_probabilities": [30, 10, 3, 0, 0],
    "tarot_spawn_mode": "count",
    "tarot_cell_probability": 30,
    "clock_start": 180,
    "clock_increment": 10,
    "clock_control_enabled": False,
    "clock_control_move": 40,
    "clock_control_bonus": 400,
}
REFILL_MODES = ("immediate", "after_three")
DAMAGE_MODES = ("move", "action", "both")
TAROT_SPAWN_MODES = ("count", "per_cell")
HP_MIN = 1
HP_MAX_CHOICE = 10
COMMUNITY_SLOTS_OPTIONS = (5, 6, 7)
DEFAULT_TAROT_PROBABILITIES = [30, 10, 3, 0, 0]


def _normalize_hp(value: object, default: int | None) -> int | None:
    if value is None or value == "unlimited":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if HP_MIN <= number <= HP_MAX_CHOICE:
        return number
    return default


def _normalize_choice(value: object, options: tuple[int, ...], default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number in options else default


def _normalize_count(value: object, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(0, min(SPECIAL_COUNT_MAX, number))


def _normalize_bool(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        return value.lower() in ("1", "true", "yes", "on")
    return default


def _normalize_probabilities(value: object) -> list[int]:
    if not isinstance(value, (list, tuple)) or len(value) != 5:
        return list(DEFAULT_TAROT_PROBABILITIES)
    result: list[int] = []
    for item in value:
        try:
            number = int(item)
        except (TypeError, ValueError):
            number = 0
        result.append(max(0, min(100, number)))
    for index in range(1, 5):
        result[index] = min(result[index], result[index - 1])
    remaining = 100
    for index in range(5):
        result[index] = min(result[index], remaining)
        remaining -= result[index]
    return result


def _normalize_clock_int(value: object, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def normalize_settings(raw: object) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    settings["tarot_probabilities"] = list(DEFAULT_TAROT_PROBABILITIES)
    settings["tarot_refill_probabilities"] = list(DEFAULT_TAROT_PROBABILITIES)
    if isinstance(raw, dict):
        refill_mode = raw.get("refill_mode")
        if refill_mode in REFILL_MODES:
            settings["refill_mode"] = refill_mode
        if "refill_delay" in raw:
            settings["refill_delay"] = _normalize_clock_int(
                raw["refill_delay"], DEFAULT_SETTINGS["refill_delay"], 1, 10
            )
        if "king_hp" in raw:
            settings["king_hp"] = _normalize_hp(raw["king_hp"], DEFAULT_SETTINGS["king_hp"])
        if "castle_hp" in raw:
            settings["castle_hp"] = _normalize_hp(raw["castle_hp"], DEFAULT_SETTINGS["castle_hp"])
        damage_mode = raw.get("damage_mode")
        if damage_mode in DAMAGE_MODES:
            settings["damage_mode"] = damage_mode
        if "tarot_enabled" in raw:
            settings["tarot_enabled"] = _normalize_bool(
                raw["tarot_enabled"], DEFAULT_SETTINGS["tarot_enabled"]
            )
        if "board_size" in raw:
            settings["board_size"] = _normalize_choice(
                raw["board_size"], BOARD_SIZE_OPTIONS, DEFAULT_SETTINGS["board_size"]
            )
        if "community_slots" in raw:
            settings["community_slots"] = _normalize_choice(
                raw["community_slots"], COMMUNITY_SLOTS_OPTIONS, DEFAULT_SETTINGS["community_slots"]
            )
        if "cannon_range" in raw:
            settings["cannon_range"] = _normalize_choice(
                raw["cannon_range"], CANNON_RANGE_OPTIONS, DEFAULT_SETTINGS["cannon_range"]
            )
        if "eliminate_count" in raw:
            settings["eliminate_count"] = _normalize_count(
                raw["eliminate_count"], DEFAULT_SETTINGS["eliminate_count"]
            )
        if "protect_count" in raw:
            settings["protect_count"] = _normalize_count(
                raw["protect_count"], DEFAULT_SETTINGS["protect_count"]
            )
        if "tarot_probabilities" in raw:
            settings["tarot_probabilities"] = _normalize_probabilities(raw["tarot_probabilities"])
        if "tarot_refill_probabilities" in raw:
            settings["tarot_refill_probabilities"] = _normalize_probabilities(
                raw["tarot_refill_probabilities"]
            )
        else:
            settings["tarot_refill_probabilities"] = list(settings["tarot_probabilities"])
        spawn_mode = raw.get("tarot_spawn_mode")
        if spawn_mode in TAROT_SPAWN_MODES:
            settings["tarot_spawn_mode"] = spawn_mode
        if "tarot_cell_probability" in raw:
            settings["tarot_cell_probability"] = _normalize_clock_int(
                raw["tarot_cell_probability"],
                DEFAULT_SETTINGS["tarot_cell_probability"],
                0,
                100,
            )
        if "clock_start" in raw:
            settings["clock_start"] = _normalize_clock_int(
                raw["clock_start"], DEFAULT_SETTINGS["clock_start"], 60, 3600
            )
        if "clock_increment" in raw:
            settings["clock_increment"] = _normalize_clock_int(
                raw["clock_increment"], DEFAULT_SETTINGS["clock_increment"], 0, 300
            )
        if "clock_control_enabled" in raw:
            settings["clock_control_enabled"] = _normalize_bool(
                raw["clock_control_enabled"], DEFAULT_SETTINGS["clock_control_enabled"]
            )
        if "clock_control_move" in raw:
            settings["clock_control_move"] = _normalize_clock_int(
                raw["clock_control_move"], DEFAULT_SETTINGS["clock_control_move"], 1, 100
            )
        if "clock_control_bonus" in raw:
            settings["clock_control_bonus"] = _normalize_clock_int(
                raw["clock_control_bonus"], DEFAULT_SETTINGS["clock_control_bonus"], 0, 3600
            )
    return settings


def settings_error(settings: dict) -> str:
    board_size = int(settings["board_size"])
    required = board_size * board_size + 8
    available = 52 + int(settings["eliminate_count"]) + int(settings["protect_count"])
    if available < required:
        return (
            f"Некорректные настройки: для поля {board_size}×{board_size} нужно "
            f"минимум {required} карт в основной колоде, сейчас {available}."
        )
    return ""


# Карты таро: (id, вес). Частые карты имеют больший вес, редкие — меньший.
TAROT_DEFINITIONS = [
    ("tarot_fool", 0.3),
    ("tarot_magician", 3.0),
    ("tarot_high_priestess", 0.1),
    ("tarot_empress", 0.2),
    ("tarot_emperor", 0.1),
    ("tarot_hierophant", 0.1),
    ("tarot_lovers", 0.1),
    ("tarot_chariot", 15.0),
    ("tarot_justice", 3.0),
    ("tarot_hermit", 4.0),
    ("tarot_wheel", 3.0),
    ("tarot_strength", 5.0),
    ("tarot_hanged_man", 5.0),
    ("tarot_death", 7.0),
    ("tarot_temperance", 7.0),
    ("tarot_devil", 3.0),
    ("tarot_tower", 8.0),
    ("tarot_star", 9.0),
    ("tarot_moon", 9.0),
    ("tarot_sun", 9.0),
    ("tarot_judgement", 0.1),
    ("tarot_world", 9.0),
]
TAROT_WEIGHTS = dict(TAROT_DEFINITIONS)

# Карты, которые могут появиться на поле только один раз за партию.
UNIQUE_TAROT_IDS = {
    "tarot_fool",
    "tarot_magician",
    "tarot_empress",
    "tarot_emperor",
    "tarot_justice",
    "tarot_hermit",
    "tarot_judgement",
}


SUITS = ("c", "d", "h", "s")
SUIT_FILE = {
    "c": "clubs",
    "d": "diamonds",
    "h": "hearts",
    "s": "spades",
}
RANK_FILE = {
    2: "2",
    3: "3",
    4: "4",
    5: "5",
    6: "6",
    7: "7",
    8: "8",
    9: "9",
    10: "10",
    11: "jack",
    12: "queen",
    13: "king",
    14: "ace",
}

ADJACENT_OFFSETS = [
    (-1, -1), (0, -1), (1, -1),
    (-1, 0), (1, 0),
    (-1, 1), (0, 1), (1, 1),
]
KNIGHT_OFFSETS = [
    (1, -2), (2, -1), (2, 1), (1, 2),
    (-1, 2), (-2, 1), (-2, -1), (-1, -2),
]
ROOK_DIRECTIONS = [(1, 0), (-1, 0), (0, 1), (0, -1)]
BISHOP_DIRECTIONS = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
QUEEN_DIRECTIONS = ROOK_DIRECTIONS + BISHOP_DIRECTIONS

CASTLE_DIRECTION_ORDER = ["ne", "se", "sw", "nw"]
WALL_DIRECTIONS = {
    "left": (-1, 0),
    "right": (1, 0),
    "up": (0, -1),
    "down": (0, 1),
}
CASTLE_DIRECTION_CELLS = {
    "ne": (1, -1),
    "se": (1, 1),
    "sw": (-1, 1),
    "nw": (-1, -1),
}


class GameError(Exception):
    pass


def build_deck() -> list[Card]:
    deck: list[Card] = []
    for suit in SUITS:
        for rank in range(2, 15):
            deck.append(Card(f"{SUIT_FILE[suit]}_{RANK_FILE[rank]}", rank, suit))
    return deck


def build_special_cards(eliminate_count: int = 8, protect_count: int = 8) -> list[Card]:
    return (
        [Card("m_1", 0, "m", "eliminate") for _ in range(eliminate_count)]
        + [Card("m_s", 0, "m", "protect") for _ in range(protect_count)]
    )


def build_tarot_deck() -> list[Card]:
    return [Card(tarot_id, 0, "t", "tarot") for tarot_id, _weight in TAROT_DEFINITIONS]


def other_side(side: str) -> str:
    return "black" if side == "white" else "white"


class Game:
    def __init__(
        self,
        settings: dict | None = None,
        nicknames: dict | None = None,
        ratings: dict | None = None,
    ) -> None:
        self.settings = normalize_settings(settings)
        nick_data = nicknames if isinstance(nicknames, dict) else {}
        self.nicknames = {
            "white": str(nick_data.get("white") or "Игрок"),
            "black": str(nick_data.get("black") or "Игрок"),
        }
        rating_data = ratings if isinstance(ratings, dict) else {}
        self.ratings = {
            "white": int(rating_data.get("white") or 1200),
            "black": int(rating_data.get("black") or 1200),
        }
        self.rating_changes = {"white": 0, "black": 0}
        self.community_slots = int(self.settings["community_slots"])
        self.refill_delay = int(self.settings["refill_delay"])
        self.pending_refills: dict[int, int] = {}
        self.tarot_probabilities = list(self.settings["tarot_probabilities"])
        self.tarot_refill_probabilities = list(self.settings["tarot_refill_probabilities"])
        self.tarot_spawn_mode = str(self.settings["tarot_spawn_mode"])
        self.tarot_cell_probability = int(self.settings["tarot_cell_probability"])
        self.clock_start = int(self.settings["clock_start"])
        self.clock_increment = int(self.settings["clock_increment"])
        self.clock_control_enabled = bool(self.settings["clock_control_enabled"])
        self.clock_control_move = int(self.settings["clock_control_move"])
        self.clock_control_bonus = int(self.settings["clock_control_bonus"])
        self.clock_remaining = {"white": self.clock_start, "black": self.clock_start}
        self.clock_move_counts = {"white": 0, "black": 0}
        self.clock_last_tick = time.monotonic()
        self.refill_after_three_done = False
        self.board_size = int(self.settings["board_size"])
        self.cannon_range = int(self.settings["cannon_range"])
        self.tarot_enabled = bool(self.settings["tarot_enabled"])
        self.discard: list[Card] = []

        self.deck = build_deck()
        random.shuffle(self.deck)

        self.hands: dict[str, list[Card]] = {"white": [], "black": []}
        self.hands["black"].append(self.deck.pop())
        self.hands["white"].append(self.deck.pop())
        self.hands["black"].append(self.deck.pop())
        self.hands["white"].append(self.deck.pop())

        # Специальные карты не раздаются на руку, но участвуют в поле и колоде.
        self.deck.extend(
            build_special_cards(
                int(self.settings["eliminate_count"]),
                int(self.settings["protect_count"]),
            )
        )
        random.shuffle(self.deck)

        self.tarot_deck = build_tarot_deck() if self.tarot_enabled else []
        self.used_unique_tarots: set[str] = set()
        self.board: list[Card | None] = [None] * (self.board_size * self.board_size)
        n = self.board_size
        starting_cells = {
            (1, n - 1), (n - 2, n - 1),
            (1, 0), (n - 2, 0),
        }
        available_cells = [
            (index % self.board_size, index // self.board_size)
            for index in range(self.board_size * self.board_size)
            if (index % self.board_size, index // self.board_size) not in starting_cells
        ]

        if self.tarot_enabled and self.tarot_spawn_mode == "per_cell":
            chance = self.tarot_cell_probability / 100.0
            for cell in available_cells:
                if random.random() < chance:
                    card = self._draw_tarot_card()
                    if card is not None:
                        self.board[self._cell_index(cell)] = card
        else:
            tarot_count = self._roll_initial_tarot_count() if self.tarot_enabled else 0
            tarot_cells = random.sample(available_cells, tarot_count)
            for cell in tarot_cells:
                card = self._draw_tarot_card()
                if card is not None:
                    self.board[self._cell_index(cell)] = card

        for cell in available_cells:
            index = self._cell_index(cell)
            if self.board[index] is None:
                card = self._draw_main_card()
                if card is not None:
                    self.board[index] = card

        self.community: list[Card | None] = [None] * self.community_slots
        self.community_auras: set[int] = set()
        self.board_auras: set[int] = set()

        self.pieces: dict[str, tuple[int, int]] = {
            "white_king": (1, n - 1),
            "white_castle": (n - 2, n - 1),
            "black_king": (1, 0),
            "black_castle": (n - 2, 0),
        }
        self.king_hp_max = self.settings["king_hp"]
        self.castle_hp_max = self.settings["castle_hp"]
        self.king_hp = {"white": self.king_hp_max, "black": self.king_hp_max}
        self.castle_hp = {"white": self.castle_hp_max, "black": self.castle_hp_max}
        self.castle_directions = {"white_castle": "nw", "black_castle": "sw"}
        self.current_player = "white"
        self.game_over = False
        self.result: dict | None = None
        self.fool_active = False
        self.magician_active = False
        self.justice_active = False
        self.hermit_active = False
        self.active_tarots: list[str] = []
        self.pending_tarot: dict | None = None
        self.walls: set[tuple[str, int, int]] = set()
        self.empress: dict | None = None
        self.initial_snapshot = self._snapshot_state()

    def _snapshot_state(self) -> dict:
        return {
            "deck": list(self.deck),
            "discard": list(self.discard),
            "hands": {side: list(cards) for side, cards in self.hands.items()},
            "board": list(self.board),
            "community": list(self.community),
            "community_auras": set(self.community_auras),
            "board_auras": set(self.board_auras),
            "pieces": dict(self.pieces),
            "king_hp": dict(self.king_hp),
            "castle_hp": dict(self.castle_hp),
            "castle_directions": dict(self.castle_directions),
            "current_player": self.current_player,
            "tarot_deck": list(self.tarot_deck),
            "used_unique_tarots": set(self.used_unique_tarots),
            "fool_active": self.fool_active,
            "magician_active": self.magician_active,
            "justice_active": self.justice_active,
            "hermit_active": self.hermit_active,
            "active_tarots": list(self.active_tarots),
            "walls": set(self.walls),
            "empress": (
                {
                    **self.empress,
                    "board": list(self.empress.get("board", [])),
                }
                if self.empress is not None
                else None
            ),
            "nicknames": dict(self.nicknames),
            "clock_remaining": dict(self.clock_remaining),
            "clock_move_counts": dict(self.clock_move_counts),
            "pending_refills": dict(self.pending_refills),
        }

    def _restore_initial_state(self) -> None:
        snapshot = self.initial_snapshot
        self.deck = list(snapshot["deck"])
        self.discard = list(snapshot["discard"])
        self.hands = {side: list(cards) for side, cards in snapshot["hands"].items()}
        self.board = list(snapshot["board"])
        self.community = list(snapshot["community"])
        self.community_auras = set(snapshot["community_auras"])
        self.board_auras = set(snapshot.get("board_auras", set()))
        self.pieces = dict(snapshot["pieces"])
        self.king_hp = dict(snapshot["king_hp"])
        self.castle_hp = dict(snapshot["castle_hp"])
        self.castle_directions = dict(snapshot["castle_directions"])
        self.current_player = snapshot["current_player"]
        self.tarot_deck = list(snapshot["tarot_deck"])
        self.used_unique_tarots = set(snapshot.get("used_unique_tarots", set()))
        self.fool_active = snapshot["fool_active"]
        self.magician_active = snapshot.get("magician_active", False)
        self.justice_active = snapshot["justice_active"]
        self.hermit_active = snapshot["hermit_active"]
        self.active_tarots = list(snapshot.get("active_tarots", []))
        self.walls = set(snapshot["walls"])
        self.nicknames = dict(snapshot["nicknames"])
        self.clock_remaining = dict(snapshot["clock_remaining"])
        self.clock_move_counts = dict(snapshot["clock_move_counts"])
        self.clock_last_tick = time.monotonic()
        self.pending_refills = dict(snapshot["pending_refills"])
        empress = snapshot["empress"]
        self.empress = (
            {**empress, "board": list(empress["board"])} if empress is not None else None
        )
        self.pending_tarot = None
        self.refill_after_three_done = False
        self.game_over = False
        self.result = None

    # ------------------------------------------------------------------
    # Состояние для клиента
    # ------------------------------------------------------------------

    def state_for(self, side: str) -> dict:
        opponent = other_side(side)
        return {
            "you": side,
            "opponent": opponent,
            "nickname": self.nicknames.get(side, "Игрок"),
            "opponent_nickname": self.nicknames.get(opponent, "Игрок"),
            "nicknames": dict(self.nicknames),
            "rating": self.ratings.get(side, 1200),
            "opponent_rating": self.ratings.get(opponent, 1200),
            "ratings": dict(self.ratings),
            "rating_changes": dict(self.rating_changes),
            "hand": [card.to_dict() for card in self.hands[side]],
            "opponent_hand": (
                [card.to_dict() for card in self.hands[opponent]]
                if HANDS_PUBLIC
                else None
            ),
            "hands_public": HANDS_PUBLIC,
            "board": [_card_payload(card) for card in self.board],
            "community": [_card_payload(card) for card in self.community],
            "community_size": len(self.community),
            "pieces": {
                piece_id: [cell[0], cell[1]]
                for piece_id, cell in self.pieces.items()
            },
            "castle_directions": dict(self.castle_directions),
            "hp": dict(self.king_hp),
            "castle_hp": dict(self.castle_hp),
            "hp_max": {"king": self.king_hp_max, "castle": self.castle_hp_max},
            "current_player": self.current_player,
            "deck_count": len(self.deck),
            "discard_count": len(self.discard),
            "board_size": self.board_size,
            "cannon_range": self.cannon_range,
            "game_over": self.game_over,
            "settings": dict(self.settings),
            "community_auras": sorted(self.community_auras),
            "board_auras": sorted(self.board_auras),
            "active_tarots": list(self.active_tarots),
            "fool_active": self.fool_active,
            "magician_active": self.magician_active,
            "justice_active": self.justice_active,
            "hermit_active": self.hermit_active,
            "tarot_pending": (
                dict(self.pending_tarot)
                if self.pending_tarot and self.pending_tarot.get("side") == side
                else None
            ),
            "walls": [[orient, x, y] for orient, x, y in sorted(self.walls)],
            "empress": (
                {
                    **self.empress,
                    "board": list(self.empress.get("board", [])),
                }
                if self.empress is not None
                else None
            ),
            "clock": self.clock_payload(),
            "result": self._result_payload() if self.game_over else None,
        }

    def _result_payload(self) -> dict | None:
        """Итоговые комбинации открыты независимо от HANDS_PUBLIC."""
        if self.result is None:
            return None

        winner = self.result["winner"]
        winner_name = ""
        if winner in ("white", "black"):
            winner_name = self.result[winner]["display_name"]

        def side_payload(side: str) -> dict:
            entry = self.result.get(side, {})
            return {
                "display_name": entry.get("display_name", ""),
                "cards": [card.to_dict() for card in entry.get("cards", [])],
            }

        return {
            "winner": winner,
            "winner_name": winner_name,
            "reason": self.result.get("reason", "showdown"),
            "note": self.result.get("note", ""),
            "white": side_payload("white"),
            "black": side_payload("black"),
        }

    # ------------------------------------------------------------------
    # Действия игрока
    # ------------------------------------------------------------------

    def move(self, side: str, piece_id: str, target: tuple[int, int]) -> None:
        self._ensure_turn(side)
        if piece_id not in self.pieces or not piece_id.startswith(f"{side}_"):
            raise GameError("Это не ваша фигура.")

        origin = self.pieces[piece_id]
        if not self._in_bounds(target):
            raise GameError("Целевая клетка за пределами поля.")
        if target == origin:
            raise GameError("Фигура уже стоит на этой клетке.")
        if self._is_occupied(target, piece_id):
            raise GameError("Целевая клетка уже занята другой фигурой.")
        if target not in self.movement_targets(piece_id):
            raise GameError("Так эта фигура ходить не может.")

        takes_damage = (
            self.settings["damage_mode"] in ("move", "both")
            and target in self.protected_cells(other_side(side))
        )
        origin_index = self._cell_index(origin)
        origin_was_empty = self.board[origin_index] is None
        target_index = self._cell_index(target)

        self.pending_refills.pop(target_index, None)
        self.pieces[piece_id] = target

        if self.settings["refill_mode"] == "immediate" and origin_was_empty:
            self.pending_refills[origin_index] = self.refill_delay

        if takes_damage:
            self._apply_damage(side, piece_id)
        self._advance_turn()

    def rotate(self, side: str, step: int) -> None:
        self._ensure_turn(side)
        castle_id = f"{side}_castle"
        if castle_id not in self.pieces:
            raise GameError("У вас больше нет пушки.")
        if self.cannon_range >= 3:
            raise GameError("Пушка 3×3 не поворачивается.")
        if step not in (-1, 1):
            raise GameError("Неверное направление поворота.")

        current = self.castle_directions.get(castle_id, "nw")
        try:
            index = CASTLE_DIRECTION_ORDER.index(current)
        except ValueError:
            index = len(CASTLE_DIRECTION_ORDER) - 1
        self.castle_directions[castle_id] = CASTLE_DIRECTION_ORDER[
            (index + step) % len(CASTLE_DIRECTION_ORDER)
        ]
        self._advance_turn()

    def collect(self, side: str) -> None:
        self._ensure_turn(side)
        if not self.can_collect_for(side):
            raise GameError("Сейчас нельзя взять карту.")

        king_cell = self.pieces[f"{side}_king"]
        board_index = self._cell_index(king_cell)
        card = self.board[board_index]
        if card is None:
            raise GameError("Под фигурой нет карты.")

        if card.kind == "tarot":
            # Таро применяется сразу или запрашивает цель у игрока.
            self.board[board_index] = None
            self.board_auras.discard(board_index)
            self._damage_for_card_action(side, king_cell)
            outcome = self._apply_tarot_effect(side, card.id)
            if outcome == "advance":
                self._advance_turn()
            return

        if card.kind != "card":
            raise GameError("Особую карту нужно применить к цели.")

        slot_index = next(
            (index for index, slot in enumerate(self.community) if slot is None),
            None,
        )
        if slot_index is None:
            raise GameError("Все общие ячейки уже заполнены.")

        self.community[slot_index] = card
        self.board[board_index] = None
        self.board_auras.discard(board_index)
        self.community_auras.discard(slot_index)
        self._maybe_refill_after_three()
        self._damage_for_card_action(side, king_cell)
        self._advance_turn()

    def _remember_active_tarot(self, tarot_id: str) -> None:
        if tarot_id not in self.active_tarots:
            self.active_tarots.append(tarot_id)

    def _apply_tarot_effect(self, side: str, tarot_id: str) -> str:
        effect = tarot_id.removeprefix("tarot_")
        if effect == "fool":
            self.fool_active = True
            self._remember_active_tarot(tarot_id)
            return "advance"
        if effect == "high_priestess":
            self._refill_field_from_pool()
            return "advance"
        if effect == "empress":
            self.empress = {
                "active": True,
                "board": [None] * 9,
                "x_side": side,
                "o_side": other_side(side),
                "turn": side,
                "winner": None,
            }
            return "stop"
        if effect == "emperor":
            self._force_finish(
                random.choice(["white", "black"]),
                "tarot_emperor",
                "Правила изменены картой The Emperor: победитель выбран случайно.",
            )
            return "stop"
        if effect == "hierophant":
            self._restore_initial_state()
            return "stop"
        if effect == "lovers":
            self.hands["white"], self.hands["black"] = self.hands["black"], self.hands["white"]
            return "advance"
        if effect == "justice":
            self.justice_active = True
            self._remember_active_tarot(tarot_id)
            return "advance"
        if effect == "hermit":
            self.hermit_active = True
            self._remember_active_tarot(tarot_id)
            return "advance"
        if effect == "magician":
            self.magician_active = True
            self._remember_active_tarot(tarot_id)
            return "advance"
        if effect == "death":
            opponent = other_side(side)
            self._apply_damage(opponent, f"{opponent}_king")
            return "advance"
        if effect == "temperance":
            current = self.king_hp.get(side)
            if current is not None:
                self.king_hp[side] = current + 1
            return "advance"
        if effect == "judgement":
            self._force_finish(
                side,
                "tarot_judgement",
                "Правила изменены картой Judgement: мгновенная победа.",
            )
            return "stop"
        if effect in (
            "chariot", "wheel", "strength", "hanged_man", "devil",
            "star", "moon", "sun", "world", "tower",
        ):
            if effect in ("star", "moon", "sun", "world"):
                if not any(
                    card is not None and card.kind == "card"
                    for card in self.community
                ):
                    return "advance"
            if effect == "devil" and all(card is not None for card in self.community):
                return "advance"
            if effect == "wheel" and not any(
                card is not None and card.kind == "card" for card in self.board
            ):
                return "advance"
            self.pending_tarot = {"side": side, "effect": effect, "tarot_id": tarot_id}
            return "wait"
        return "advance"

    def apply_tarot_choice(self, side: str, payload: dict) -> None:
        self._ensure_turn(side)
        pending = self.pending_tarot
        if not pending or pending.get("side") != side:
            raise GameError("Нет ожидающего эффекта таро.")
        effect = str(pending.get("effect", ""))

        if effect == "chariot":
            cell = self._payload_cell(payload)
            king_id = f"{side}_king"
            if king_id not in self.pieces:
                raise GameError("У вас больше нет фигуры.")
            origin = self.pieces[king_id]
            if cell == origin:
                raise GameError("Выберите другую клетку.")
            if self._is_occupied(cell, king_id):
                raise GameError("Клетка занята другой фигурой.")
            self.pending_refills.pop(self._cell_index(cell), None)
            self.pieces[king_id] = cell
            if (
                self.settings["damage_mode"] in ("move", "both")
                and cell in self.protected_cells(other_side(side))
            ):
                self._apply_damage(side, king_id)
        elif effect == "wheel":
            hand_index = int(payload.get("index", -1))
            hand = self.hands.get(side, [])
            if hand_index < 0 or hand_index >= len(hand):
                raise GameError("Некорректная карта в руке.")
            cell = self._payload_cell(payload)
            index = self._cell_index(cell)
            board_card = self.board[index]
            if board_card is None or board_card.kind != "card":
                raise GameError("На выбранной клетке нет обычной карты.")
            self.board[index] = hand[hand_index]
            self.board_auras.discard(index)
            hand[hand_index] = board_card
        elif effect in ("strength", "hanged_man"):
            delta = 1 if effect == "strength" else -1
            target = str(payload.get("target", ""))
            if target == "board":
                cell = self._payload_cell(payload)
                index = self._cell_index(cell)
                card = self.board[index]
                if card is None or card.kind != "card":
                    raise GameError("На выбранной клетке нет обычной карты.")
                self.board[index] = self._adjust_card_rank(card, delta)
            elif target == "hand":
                hand_index = int(payload.get("index", -1))
                hand = self.hands.get(side, [])
                if hand_index < 0 or hand_index >= len(hand):
                    raise GameError("Некорректная карта в руке.")
                hand[hand_index] = self._adjust_card_rank(hand[hand_index], delta)
            elif target == "community":
                slot = int(payload.get("slot", -1))
                if slot < 0 or slot >= len(self.community):
                    raise GameError("Некорректная общая ячейка.")
                card = self.community[slot]
                if card is None or card.kind != "card":
                    raise GameError("В выбранной ячейке нет обычной карты.")
                if slot in self.community_auras:
                    raise GameError("Защищённую карту нельзя изменить.")
                self.community[slot] = self._adjust_card_rank(card, delta)
            else:
                raise GameError("Некорректная цель для эффекта таро.")
        elif effect in ("star", "moon", "sun", "world"):
            suit = {"star": "d", "moon": "c", "sun": "h", "world": "s"}[effect]
            slot = int(payload.get("slot", -1))
            if slot < 0 or slot >= len(self.community):
                raise GameError("Некорректная общая ячейка.")
            card = self.community[slot]
            if card is None or card.kind != "card":
                raise GameError("В выбранной ячейке нет обычной карты.")
            if slot in self.community_auras:
                raise GameError("Защищённую карту нельзя изменить.")
            self.community[slot] = Card(
                f"{SUIT_FILE[suit]}_{RANK_FILE[card.rank]}",
                card.rank,
                suit,
            )
        elif effect == "devil":
            suit = str(payload.get("suit", ""))
            if suit not in SUITS:
                raise GameError("Некорректная масть.")
            try:
                rank = int(payload.get("rank", 0))
            except (TypeError, ValueError):
                raise GameError("Некорректный номинал.")
            if rank < 2 or rank > 14:
                raise GameError("Некорректный номинал.")
            slot = next(
                (index for index, card in enumerate(self.community) if card is None),
                None,
            )
            if slot is None:
                raise GameError("Все общие ячейки уже заполнены.")
            self.community[slot] = Card(
                f"{SUIT_FILE[suit]}_{RANK_FILE[rank]}",
                rank,
                suit,
            )
            self._maybe_refill_after_three()
        elif effect == "tower":
            point_raw = payload.get("point")
            if not isinstance(point_raw, list) or len(point_raw) != 2:
                raise GameError("Некорректная точка стенки.")
            point = (int(point_raw[0]), int(point_raw[1]))
            self._place_wall(point, str(payload.get("direction", "")))
        else:
            raise GameError("Неизвестный эффект таро.")

        self.pending_tarot = None
        self._advance_turn()

    def tic_tac_toe(self, side: str, cell: int) -> None:
        if self.game_over:
            raise GameError("Игра уже закончена.")
        if self.empress is None or not self.empress.get("active"):
            raise GameError("Партия в крестики-нолики не идёт.")
        if side != self.empress.get("turn"):
            raise GameError("Сейчас не ваш ход в крестики-нолики.")
        board = self.empress["board"]
        if cell < 0 or cell >= 9 or board[cell] is not None:
            raise GameError("Клетка занята или некорректна.")

        symbol = "X" if side == self.empress["x_side"] else "O"
        board[cell] = symbol
        lines = (
            (0, 1, 2), (3, 4, 5), (6, 7, 8),
            (0, 3, 6), (1, 4, 7), (2, 5, 8),
            (0, 4, 8), (2, 4, 6),
        )
        winner_symbol = None
        for a, b, c in lines:
            if board[a] == board[b] == board[c] is not None:
                winner_symbol = board[a]
                break

        if winner_symbol is not None:
            self.empress["winner"] = winner_symbol
            self.empress["active"] = False
            winner_side = (
                self.empress["x_side"]
                if winner_symbol == "X"
                else self.empress["o_side"]
            )
            self._force_finish(
                winner_side,
                "empress_tictactoe",
                f"Партия в крестики-нолики: победили {winner_symbol}.",
            )
            return

        if all(value is not None for value in board):
            self.empress["winner"] = "draw"
            self.empress["active"] = False
            self._force_finish(
                "draw",
                "empress_tictactoe",
                "Партия в крестики-нолики закончилась вничью.",
            )
            return

        self.empress["turn"] = other_side(side)

    def _payload_cell(self, payload: dict) -> tuple[int, int]:
        raw = payload.get("cell")
        if not isinstance(raw, list) or len(raw) != 2:
            raise GameError("Некорректная клетка.")
        cell = (int(raw[0]), int(raw[1]))
        if not self._in_bounds(cell):
            raise GameError("Клетка за пределами поля.")
        return cell

    def _adjust_card_rank(self, card: Card, delta: int) -> Card:
        rank = card.rank + delta
        if rank > 14:
            rank = 2
        elif rank < 2:
            rank = 14
        return Card(
            f"{SUIT_FILE[card.suit]}_{RANK_FILE[rank]}",
            rank,
            card.suit,
            "card",
        )

    def _refill_field_from_pool(self) -> None:
        self.pending_refills.clear()
        self.board_auras.clear()
        for index, card in enumerate(self.board):
            if card is not None:
                if card.kind == "card":
                    self.discard.append(card)
                self.board[index] = None

        occupied = set(self.pieces.values())
        for index in range(self.board_size * self.board_size):
            cell = (index % self.board_size, index // self.board_size)
            if cell in occupied:
                continue
            card = self._draw_main_card()
            if card is None:
                break
            self.board[index] = card

    def _force_finish(self, winner: str, reason: str, note: str) -> None:
        self._finish_game()
        if self.result is None:
            return
        self.result["winner"] = winner
        self.result["reason"] = reason
        self.result["note"] = note
        self.result["winner_name"] = self.result.get(winner, {}).get("display_name", "")
        self.game_over = True

    def debug_replace_tarot(self, cell: tuple[int, int], tarot_id: str) -> None:
        if tarot_id not in TAROT_WEIGHTS:
            raise GameError("Неизвестная карта таро.")
        if not self._in_bounds(cell):
            raise GameError("Клетка за пределами поля.")
        index = self._cell_index(cell)
        self.pending_refills.pop(index, None)
        self.board_auras.discard(index)
        self.board[index] = Card(tarot_id, 0, "t", "tarot")
        if tarot_id in UNIQUE_TAROT_IDS:
            self.used_unique_tarots.add(tarot_id)

    def use_special(self, side: str, payload: dict) -> None:
        self._ensure_turn(side)
        king_id = f"{side}_king"
        if king_id not in self.pieces:
            raise GameError("У вас больше нет фигуры.")

        source_cell = self.pieces[king_id]
        source_index = self._cell_index(source_cell)
        source_card = self.board[source_index]
        if source_card is None or source_card.kind not in ("eliminate", "protect"):
            raise GameError("Под фигурой нет особой карты.")

        has_slot = "slot" in payload
        has_cell = "cell" in payload
        has_random = payload.get("random_field") is True
        if sum((has_slot, has_cell, has_random)) != 1:
            raise GameError("Выберите одно действие особой карты.")

        if has_random:
            if source_card.kind != "eliminate":
                raise GameError("Случайное удаление доступно только карте ликвидации.")
            self._eliminate_random_field(source_index)
        elif has_cell:
            cell_raw = payload.get("cell")
            if not isinstance(cell_raw, list) or len(cell_raw) != 2:
                raise GameError("Некорректная клетка поля.")
            cell = (int(cell_raw[0]), int(cell_raw[1]))
            if not self._in_bounds(cell):
                raise GameError("Клетка за пределами поля.")
            index = self._cell_index(cell)
            if index == source_index:
                raise GameError("Нельзя выбрать карту под своей фигурой.")
            target_card = self.board[index]
            if target_card is None:
                raise GameError("На выбранной клетке нет карты.")

            if source_card.kind == "protect":
                if index in self.board_auras:
                    raise GameError("Эта карта уже защищена.")
                self.board_auras.add(index)
            else:
                if index not in self.board_auras:
                    raise GameError(
                        "Можно снять щит с карты на поле. Незащищённую карту "
                        "на поле можно удалить только случайным выбором."
                    )
                self.board_auras.remove(index)
        else:
            slot_raw = payload.get("slot")
            try:
                slot = int(slot_raw)
            except (TypeError, ValueError):
                raise GameError("Некорректная общая ячейка.")
            if slot < 0 or slot >= len(self.community):
                raise GameError("Некорректная общая ячейка.")

            target_card = self.community[slot]
            if target_card is None:
                raise GameError("В выбранной общей ячейке нет карты.")

            if source_card.kind == "protect":
                if slot in self.community_auras:
                    raise GameError("Эта карта уже защищена.")
                self.community_auras.add(slot)
            else:
                if slot in self.community_auras:
                    self.community_auras.remove(slot)
                else:
                    self.discard.append(target_card)
                    self.community[slot] = None
                    self.community_auras.discard(slot)

        self.discard.append(source_card)
        self.board[source_index] = None
        self.board_auras.discard(source_index)
        self._damage_for_card_action(side, source_cell)
        self._advance_turn()

    def _eliminate_random_field(self, source_index: int) -> None:
        occupied_indexes = {
            self._cell_index(cell) for cell in self.pieces.values()
        }
        candidates = [
            index
            for index, card in enumerate(self.board)
            if (
                card is not None
                and index != source_index
                and index not in self.board_auras
                and index not in occupied_indexes
            )
        ]
        if not candidates:
            raise GameError("На поле нет доступных карт без щита.")
        random.shuffle(candidates)
        for index in candidates[:3]:
            card = self.board[index]
            if card is None:
                continue
            self.discard.append(card)
            self.board[index] = None
            self.board_auras.discard(index)
            self.pending_refills.pop(index, None)
            if self.settings["refill_mode"] == "immediate":
                self.pending_refills[index] = self.refill_delay

    def skip(self, side: str) -> None:
        self._ensure_turn(side)
        if self.has_any_action(side):
            raise GameError("У вас есть доступные ходы.")

        opponent = other_side(side)
        if not self.has_any_action(opponent):
            self._finish_stalemate_draw(side, opponent)
            return
        self._tick_pending_refills()
        self._award_clock(side)
        self.current_player = opponent

    def _maybe_refill_after_three(self) -> None:
        if self.settings["refill_mode"] != "after_three":
            return
        if self.refill_after_three_done:
            return
        if sum(card is not None for card in self.community) < 3:
            return

        self.refill_after_three_done = True
        occupied = set(self.pieces.values())
        empty_cells = [
            (index % self.board_size, index // self.board_size)
            for index in range(self.board_size * self.board_size)
            if self.board[index] is None
            and (index % self.board_size, index // self.board_size) not in occupied
        ]

        if self.tarot_enabled and self.tarot_spawn_mode == "per_cell":
            chance = self.tarot_cell_probability / 100.0
            for cell in empty_cells:
                index = self._cell_index(cell)
                self.board_auras.discard(index)
                if random.random() < chance:
                    card = self._draw_tarot_card()
                    if card is not None:
                        self.board[index] = card
                        continue
                card = self._draw_main_card()
                if card is not None:
                    self.board[index] = card
            return

        current_tarot = self._tarot_on_board()
        extra_tarot = self._roll_tarot_extra(current_tarot)
        tarot_cells = random.sample(empty_cells, min(extra_tarot, len(empty_cells)))
        placed_tarot: set[tuple[int, int]] = set()
        for cell in tarot_cells:
            card = self._draw_tarot_card()
            if card is None:
                break
            index = self._cell_index(cell)
            self.board_auras.discard(index)
            self.board[index] = card
            placed_tarot.add(cell)

        for cell in empty_cells:
            if cell in placed_tarot:
                continue
            card = self._draw_main_card()
            if card is None:
                break
            index = self._cell_index(cell)
            self.board_auras.discard(index)
            self.board[index] = card

    def _draw_main_card(self) -> Card | None:
        if not self.deck and self.discard:
            self.deck = self.discard
            self.discard = []
            random.shuffle(self.deck)
        if not self.deck:
            return None
        return self.deck.pop()

    def _roll_initial_tarot_count(self) -> int:
        probabilities = self.tarot_probabilities
        weights = [100 - sum(probabilities)] + probabilities
        return random.choices(range(6), weights=weights)[0]

    def _tick_pending_refills(self) -> None:
        if not self.pending_refills:
            return
        for index in list(self.pending_refills.keys()):
            cell = (index % self.board_size, index // self.board_size)
            if self._is_occupied(cell) or self.board[index] is not None:
                self.pending_refills.pop(index, None)
                continue
            remaining = self.pending_refills[index] - 1
            if remaining <= 0:
                self.pending_refills.pop(index, None)
                self._refill_immediate_cell(index)
            else:
                self.pending_refills[index] = remaining

    def _refill_immediate_cell(self, index: int) -> None:
        chance = 0.0
        if self.tarot_enabled:
            if self.tarot_spawn_mode == "per_cell":
                chance = self.tarot_cell_probability / 100.0
            else:
                current_tarot = self._tarot_on_board()
                if current_tarot < 5:
                    chance = sum(self.tarot_probabilities[current_tarot:]) / 100.0
        self.board_auras.discard(index)
        if random.random() < chance:
            card = self._draw_tarot_card()
            if card is not None:
                self.board[index] = card
                return
        card = self._draw_main_card()
        if card is not None:
            self.board[index] = card

    def _roll_tarot_extra(self, current_tarot: int) -> int:
        if not self.tarot_enabled or current_tarot >= 5:
            return 0
        probabilities = self.tarot_refill_probabilities
        no_extra = 100 - sum(probabilities[current_tarot:])
        weights = [no_extra] + probabilities[current_tarot:]
        return random.choices(range(len(weights)), weights=weights)[0]

    def _draw_tarot_card(self) -> Card | None:
        if not self.tarot_deck:
            return None
        weights = []
        for card in self.tarot_deck:
            if card.id in UNIQUE_TAROT_IDS and card.id in self.used_unique_tarots:
                weights.append(0.0)
            else:
                weights.append(TAROT_WEIGHTS.get(card.id, 0.0))
        if not any(weights):
            return None
        card = random.choices(self.tarot_deck, weights=weights, k=1)[0]
        if card.id in UNIQUE_TAROT_IDS:
            self.used_unique_tarots.add(card.id)
        return card

    def _tarot_on_board(self) -> int:
        return sum(1 for card in self.board if card is not None and card.kind == "tarot")

    def resign(self, side: str) -> None:
        if self.game_over:
            raise GameError("Игра уже закончена.")
        if side not in ("white", "black"):
            raise GameError("Неизвестная сторона.")

        winner = other_side(side)
        self.game_over = True
        if self.empress is not None:
            self.empress["active"] = False
        self.result = {
            "winner": winner,
            "reason": "opponent_left",
            "resigned_by": side,
            "white": {"name": "", "display_name": "", "cards": []},
            "black": {"name": "", "display_name": "", "cards": []},
        }

    # ------------------------------------------------------------------
    # Правила
    # ------------------------------------------------------------------

    def clock_payload(self) -> dict:
        return {
            "white": max(0.0, float(self.clock_remaining["white"])),
            "black": max(0.0, float(self.clock_remaining["black"])),
            "current": self.current_player,
            "move_counts": dict(self.clock_move_counts),
            "start": self.clock_start,
            "increment": self.clock_increment,
            "control_enabled": self.clock_control_enabled,
            "control_move": self.clock_control_move,
            "control_bonus": self.clock_control_bonus,
        }

    def sync_clock(self) -> bool:
        if self.game_over:
            return False
        now = time.monotonic()
        if self.empress is not None and self.empress.get("active"):
            self.clock_last_tick = now
            return False
        elapsed = max(0.0, now - self.clock_last_tick)
        self.clock_last_tick = now
        side = self.current_player
        self.clock_remaining[side] = max(0.0, self.clock_remaining[side] - elapsed)
        if self.clock_remaining[side] > 0:
            return False
        winner = other_side(side)
        self._force_finish(
            winner,
            "timeout",
            f"Время закончилось: {self.nicknames.get(side, side)} проиграл.",
        )
        return True

    def _award_clock(self, side: str) -> None:
        self.clock_remaining[side] = max(0.0, self.clock_remaining[side])
        self.clock_remaining[side] += self.clock_increment
        self.clock_move_counts[side] += 1
        if (
            self.clock_control_enabled
            and self.clock_move_counts[side] == self.clock_control_move
        ):
            self.clock_remaining[side] += self.clock_control_bonus
        self.clock_last_tick = time.monotonic()

    def _ensure_turn(self, side: str) -> None:
        if self.game_over:
            raise GameError("Игра уже закончена.")
        if self.empress is not None and self.empress.get("active"):
            raise GameError("Сейчас идёт партия в крестики-нолики.")
        if side != self.current_player:
            raise GameError("Сейчас не ваш ход.")

    def _advance_turn(self) -> None:
        self._tick_pending_refills()
        self._award_clock(self.current_player)
        if self.all_slots_filled():
            self._finish_game()
            return

        next_player = other_side(self.current_player)
        if not self.has_any_action(next_player) and not self.has_any_action(self.current_player):
            self._finish_stalemate_draw(self.current_player, next_player)
            return
        if not self.has_pieces(next_player):
            return

        self.current_player = next_player

    def _finish_game(self) -> None:
        self.game_over = True

        white_cards = list(self.hands["white"])
        black_cards = list(self.hands["black"])
        for card in self.community:
            if card is not None:
                white_cards.append(card)
                black_cards.append(card)

        white_hand = best_hand(
            white_cards,
            flush_by_color=self.justice_active,
            skip_straight_gap=self.hermit_active,
            magician_active=self.magician_active,
        )
        black_hand = best_hand(
            black_cards,
            flush_by_color=self.justice_active,
            skip_straight_gap=self.hermit_active,
            magician_active=self.magician_active,
        )
        comparison = compare_scores(white_hand["score"], black_hand["score"])
        winner = "white" if comparison > 0 else ("black" if comparison < 0 else "draw")

        white_name = str(white_hand["name"])
        black_name = str(black_hand["name"])
        if winner == "white" and is_decided_by_kicker(
            white_hand["score"], black_hand["score"]
        ):
            white_name += "+Старшая карта"
        elif winner == "black" and is_decided_by_kicker(
            black_hand["score"], white_hand["score"]
        ):
            black_name += "+Старшая карта"

        note = ""
        if self.fool_active and winner in ("white", "black"):
            winner = other_side(winner)
            note = (
                "Правила изменены картой The Fool: "
                "игрок с сильнейшей комбинацией проигрывает."
            )

        self.result = {
            "winner": winner,
            "note": note,
            "white": {
                "name": white_hand["name"],
                "display_name": white_name,
                "cards": white_hand["cards"],
            },
            "black": {
                "name": black_hand["name"],
                "display_name": black_name,
                "cards": black_hand["cards"],
            },
        }

    def _finish_stalemate_draw(self, side: str, opponent: str) -> None:
        if not self.has_pieces(side) and not self.has_pieces(opponent):
            note = "Ничья: ни у одного игрока не осталось фигур на поле."
            reason = "no_pieces"
        else:
            note = "Ничья: ни один из игроков не может сделать ход."
            reason = "no_moves"
        self._force_draw(reason, note)

    def _force_draw(self, reason: str, note: str) -> None:
        self._finish_game()
        if self.result is None:
            self.result = {}
        self.result["winner"] = "draw"
        self.result["reason"] = reason
        self.result["note"] = note
        self.result["winner_name"] = ""
        self.game_over = True

    def has_pieces(self, side: str) -> bool:
        return f"{side}_king" in self.pieces or f"{side}_castle" in self.pieces

    def protected_cells(self, side: str) -> set[tuple[int, int]]:
        castle_id = f"{side}_castle"
        if castle_id not in self.pieces:
            return set()

        castle_cell = self.pieces[castle_id]
        direction = CASTLE_DIRECTION_CELLS.get(
            self.castle_directions.get(castle_id, "nw"),
            CASTLE_DIRECTION_CELLS["nw"],
        )
        cells: set[tuple[int, int]] = set()
        if self.cannon_range == 3:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    target = (castle_cell[0] + dx, castle_cell[1] + dy)
                    if self._in_bounds(target):
                        cells.add(target)
            return cells

        for dx in range(self.cannon_range):
            for dy in range(self.cannon_range):
                if dx == 0 and dy == 0:
                    continue
                target = (
                    castle_cell[0] + direction[0] * dx,
                    castle_cell[1] + direction[1] * dy,
                )
                if self._in_bounds(target):
                    cells.add(target)
        return cells

    def movement_mode(self, piece_id: str) -> str:
        card = self.card_under_piece(piece_id)
        if card is None:
            return "adjacent"
        return {
            11: "knight",
            12: "bishop",
            13: "rook",
            14: "queen",
        }.get(card.rank, "adjacent")

    def _place_wall(self, point: tuple[int, int], direction: str) -> None:
        if direction not in WALL_DIRECTIONS:
            raise GameError("Некорректное направление стенки.")
        gx, gy = point
        n = self.board_size
        if not (0 <= gx <= n and 0 <= gy <= n):
            raise GameError("Точка стенки за пределами поля.")
        dx, dy = WALL_DIRECTIONS[direction]
        if dy == 0 and (gy == 0 or gy == n):
            raise GameError("Нельзя строить стенку вдоль края поля.")
        if dx == 0 and (gx == 0 or gx == n):
            raise GameError("Нельзя строить стенку вдоль края поля.")

        segments: list[tuple[str, int, int]] = []
        cx, cy = gx, gy
        for _ in range(2):
            nx, ny = cx + dx, cy + dy
            if not (0 <= nx <= n and 0 <= ny <= n):
                break
            if dy == 0:
                segments.append(("h", min(cx, nx), cy))
            else:
                segments.append(("v", cx, min(cy, ny)))
            cx, cy = nx, ny
        if not segments:
            raise GameError("Стенка не помещается на поле.")
        self.walls.update(segments)

    def _wall_path_clear(
        self, origin: tuple[int, int], target: tuple[int, int]
    ) -> bool:
        dx = 0 if target[0] == origin[0] else (1 if target[0] > origin[0] else -1)
        dy = 0 if target[1] == origin[1] else (1 if target[1] > origin[1] else -1)
        cx, cy = origin
        while (cx, cy) != target:
            nx, ny = cx + dx, cy + dy
            if self._wall_blocks_step((cx, cy), (nx, ny)):
                return False
            cx, cy = nx, ny
        return True

    def _wall_blocks_step(
        self, start: tuple[int, int], end: tuple[int, int]
    ) -> bool:
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        if dx and dy:
            vx = max(start[0], end[0])
            vy = max(start[1], end[1])
            north = ("h", vx - 1, vy) in self.walls
            south = ("h", vx, vy) in self.walls
            west = ("v", vx, vy - 1) in self.walls
            east = ("v", vx, vy) in self.walls
            if dx * dy > 0:
                return (north or east) and (south or west)
            return (north or west) and (south or east)
        if dx:
            key = ("v", max(start[0], end[0]), start[1])
        else:
            key = ("h", start[0], max(start[1], end[1]))
        return key in self.walls

    def movement_targets(self, piece_id: str) -> list[tuple[int, int]]:
        if piece_id not in self.pieces:
            return []

        origin = self.pieces[piece_id]
        mode = self.movement_mode(piece_id)
        targets: list[tuple[int, int]] = []

        if mode == "knight":
            for offset in KNIGHT_OFFSETS:
                target = (origin[0] + offset[0], origin[1] + offset[1])
                if self._in_bounds(target) and not self._is_occupied(target, piece_id):
                    targets.append(target)
            return targets

        if mode in ("bishop", "rook", "queen"):
            directions = (
                BISHOP_DIRECTIONS
                if mode == "bishop"
                else ROOK_DIRECTIONS if mode == "rook" else QUEEN_DIRECTIONS
            )
            for direction in directions:
                target = (origin[0] + direction[0], origin[1] + direction[1])
                while self._in_bounds(target):
                    if self._is_occupied(target, piece_id):
                        break
                    targets.append(target)
                    target = (target[0] + direction[0], target[1] + direction[1])
            return [target for target in targets if self._wall_path_clear(origin, target)]

        for offset in ADJACENT_OFFSETS:
            target = (origin[0] + offset[0], origin[1] + offset[1])
            if self._in_bounds(target) and not self._is_occupied(target, piece_id):
                targets.append(target)
        return [target for target in targets if self._wall_path_clear(origin, target)]

    def has_any_action(self, side: str) -> bool:
        if not self.has_pieces(side):
            return False
        if f"{side}_castle" in self.pieces and self.cannon_range == 2:
            return True
        if self.can_collect_for(side):
            return True
        for piece_id in (f"{side}_king", f"{side}_castle"):
            if piece_id in self.pieces and self.movement_targets(piece_id):
                return True
        return False

    def can_collect_for(self, side: str) -> bool:
        king_id = f"{side}_king"
        if king_id not in self.pieces:
            return False
        king_cell = self.pieces[king_id]
        card = self.board[self._cell_index(king_cell)]
        if card is None:
            return False
        if card.kind == "tarot":
            return True
        if self.all_slots_filled():
            return False
        return any(slot is None for slot in self.community)

    def all_slots_filled(self) -> bool:
        return all(card is not None for card in self.community)

    def card_under_piece(self, piece_id: str) -> Card | None:
        if piece_id not in self.pieces:
            return None
        return self.board[self._cell_index(self.pieces[piece_id])]

    def _damage_for_card_action(self, side: str, cell: tuple[int, int]) -> None:
        if self.settings["damage_mode"] not in ("action", "both"):
            return
        if cell in self.protected_cells(other_side(side)):
            self._apply_damage(side, f"{side}_king")

    def _apply_damage(self, side: str, piece_id: str) -> None:
        if piece_id == f"{side}_castle":
            self._damage_castle(side)
        else:
            self._damage_king(side)

    def _damage_king(self, side: str) -> None:
        king_id = f"{side}_king"
        if king_id not in self.pieces:
            return
        if self.king_hp_max is None:
            return
        current = self.king_hp.get(side)
        if current is None:
            return

        self.king_hp[side] = max(0, current - 1)
        if self.king_hp[side] > 0:
            return

        castle_id = f"{side}_castle"
        self.pieces.pop(king_id, None)
        if castle_id in self.pieces:
            castle_cell = self.pieces.pop(castle_id)
            self.castle_directions.pop(castle_id, None)
            self.pieces[king_id] = castle_cell
            self.king_hp[side] = self._castle_hp_for_new_king(side)
            self.castle_hp[side] = 0
        else:
            self.king_hp[side] = 0

    def _castle_hp_for_new_king(self, side: str) -> int | None:
        king_max = self.king_hp_max
        castle_current = self.castle_hp.get(side)
        if king_max is None:
            return None
        if castle_current is None:
            return king_max
        return min(castle_current, king_max)

    def _damage_castle(self, side: str) -> None:
        castle_id = f"{side}_castle"
        if castle_id not in self.pieces:
            return
        if self.castle_hp_max is None:
            return
        current = self.castle_hp.get(side)
        if current is None:
            return

        self.castle_hp[side] = max(0, current - 1)
        if self.castle_hp[side] > 0:
            return

        self.pieces.pop(castle_id, None)
        self.castle_directions.pop(castle_id, None)

    def _is_occupied(self, cell: tuple[int, int], except_piece_id: str = "") -> bool:
        for piece_id, piece_cell in self.pieces.items():
            if piece_id == except_piece_id:
                continue
            if piece_cell == cell:
                return True
        return False

    def _in_bounds(self, cell: tuple[int, int]) -> bool:
        return 0 <= cell[0] < self.board_size and 0 <= cell[1] < self.board_size

    def _cell_index(self, cell: tuple[int, int]) -> int:
        return cell[1] * self.board_size + cell[0]


def _card_payload(card: Card | None) -> dict | None:
    return card.to_dict() if card is not None else None
