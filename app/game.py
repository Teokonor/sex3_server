from __future__ import annotations

import random
from typing import Iterable

from .poker import (
    Card,
    best_hand,
    combination_cards,
    compare_scores,
    is_decided_by_kicker,
)

BOARD_SIZE = 5
BOARD_SIZE_OPTIONS = (5, 6, 7)
CANNON_RANGE_OPTIONS = (2, 3, 4)
SPECIAL_COUNT_MAX = 15
HANDS_PUBLIC = True  # Руки открыты. Логика итоговых комбинаций от этого не зависит.

# Настройки партии. Новые варианты правил добавляются сюда и в normalize_settings().
DEFAULT_SETTINGS = {
    "refill_mode": "immediate",
    "king_hp": 2,
    "castle_hp": 5,
    "damage_mode": "move",
    "tarot_enabled": True,
    "board_size": 5,
    "cannon_range": 2,
    "eliminate_count": 8,
    "protect_count": 8,
}
REFILL_MODES = ("immediate", "after_three")
DAMAGE_MODES = ("move", "action", "both")
HP_MIN = 1
HP_MAX_CHOICE = 10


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


def normalize_settings(raw: object) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        refill_mode = raw.get("refill_mode")
        if refill_mode in REFILL_MODES:
            settings["refill_mode"] = refill_mode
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
    ("tarot_fool", 30),
    ("tarot_magician", 22),
    ("tarot_high_priestess", 18),
    ("tarot_empress", 14),
    ("tarot_emperor", 12),
    ("tarot_hierophant", 11),
    ("tarot_lovers", 10),
    ("tarot_chariot", 9),
    ("tarot_strength", 8),
    ("tarot_hermit", 7),
    ("tarot_wheel", 6),
    ("tarot_justice", 5),
    ("tarot_hanged_man", 4),
    ("tarot_death", 3),
    ("tarot_temperance", 3),
    ("tarot_devil", 2),
    ("tarot_tower", 2),
    ("tarot_star", 2),
    ("tarot_moon", 2),
    ("tarot_sun", 2),
    ("tarot_judgement", 1),
    ("tarot_world", 1),
]
TAROT_WEIGHTS = dict(TAROT_DEFINITIONS)
TAROT_COUNT_WEIGHTS = [57, 30, 10, 3]  # 0, 1, 2, 3 карты таро на старте
TAROT_REFILL_CHANCE = {0: 0.43, 1: 0.13, 2: 0.03}  # immediate refill
TAROT_AFTER_THREE_WEIGHTS = {
    0: [57, 30, 10, 3],
    1: [87, 10, 3],
    2: [97, 3],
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
    def __init__(self, settings: dict | None = None) -> None:
        self.settings = normalize_settings(settings)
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

        tarot_count = (
            random.choices(range(4), weights=TAROT_COUNT_WEIGHTS)[0]
            if self.tarot_enabled
            else 0
        )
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

        self.community: list[Card | None] = [None] * 5
        self.community_auras: set[int] = set()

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

    # ------------------------------------------------------------------
    # Состояние для клиента
    # ------------------------------------------------------------------

    def state_for(self, side: str) -> dict:
        opponent = other_side(side)
        return {
            "you": side,
            "opponent": opponent,
            "hand": [card.to_dict() for card in self.hands[side]],
            "opponent_hand": (
                [card.to_dict() for card in self.hands[opponent]]
                if HANDS_PUBLIC
                else None
            ),
            "hands_public": HANDS_PUBLIC,
            "board": [_card_payload(card) for card in self.board],
            "community": [_card_payload(card) for card in self.community],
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

        self.pieces[piece_id] = target

        if self.settings["refill_mode"] == "immediate" and origin_was_empty:
            self._refill_immediate_cell(origin_index)

        if takes_damage:
            self._apply_damage(side, piece_id)
        self._advance_turn()

    def rotate(self, side: str, step: int) -> None:
        self._ensure_turn(side)
        castle_id = f"{side}_castle"
        if castle_id not in self.pieces:
            raise GameError("У вас больше нет пушки.")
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
            # Таро пока ничего не делает: просто освобождает клетку под фигурой.
            self.board[board_index] = None
            self._damage_for_card_action(side, king_cell)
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
        self.community_auras.discard(slot_index)
        self._maybe_refill_after_three()
        self._damage_for_card_action(side, king_cell)
        self._advance_turn()

    def use_special(self, side: str, slot: int) -> None:
        self._ensure_turn(side)
        king_id = f"{side}_king"
        if king_id not in self.pieces:
            raise GameError("У вас больше нет фигуры.")

        source_cell = self.pieces[king_id]
        source_index = self._cell_index(source_cell)
        source_card = self.board[source_index]
        if source_card is None or source_card.kind not in ("eliminate", "protect"):
            raise GameError("Под фигурой нет особой карты.")
        if slot < 0 or slot >= len(self.community):
            raise GameError("Некорректная общая ячейка.")

        target_card = self.community[slot]
        if target_card is None:
            raise GameError("В выбранной общей ячейке нет карты.")

        if source_card.kind == "protect":
            if slot in self.community_auras:
                raise GameError("Эта карта уже защищена.")
            self.community_auras.add(slot)
        elif source_card.kind == "eliminate":
            if slot in self.community_auras:
                self.community_auras.remove(slot)
            else:
                self.discard.append(target_card)
                self.community[slot] = None
                self.community_auras.discard(slot)

        self.discard.append(source_card)
        self.board[source_index] = None
        self._damage_for_card_action(side, source_cell)
        self._advance_turn()

    def skip(self, side: str) -> None:
        self._ensure_turn(side)
        if self.has_any_action(side):
            raise GameError("У вас есть доступные ходы.")

        opponent = other_side(side)
        if not self.has_pieces(opponent):
            self._finish_game()
            return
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

        current_tarot = self._tarot_on_board()
        extra_tarot = self._roll_tarot_extra(current_tarot)
        tarot_cells = random.sample(empty_cells, min(extra_tarot, len(empty_cells)))
        placed_tarot: set[tuple[int, int]] = set()
        for cell in tarot_cells:
            card = self._draw_tarot_card()
            if card is None:
                break
            self.board[self._cell_index(cell)] = card
            placed_tarot.add(cell)

        for cell in empty_cells:
            if cell in placed_tarot:
                continue
            card = self._draw_main_card()
            if card is None:
                break
            self.board[self._cell_index(cell)] = card

    def _draw_main_card(self) -> Card | None:
        if not self.deck and self.discard:
            self.deck = self.discard
            self.discard = []
            random.shuffle(self.deck)
        if not self.deck:
            return None
        return self.deck.pop()

    def _refill_immediate_cell(self, index: int) -> None:
        current_tarot = self._tarot_on_board()
        chance = TAROT_REFILL_CHANCE.get(current_tarot, 0.0) if self.tarot_enabled else 0.0
        if random.random() < chance:
            card = self._draw_tarot_card()
            if card is not None:
                self.board[index] = card
                return
        card = self._draw_main_card()
        if card is not None:
            self.board[index] = card

    def _roll_tarot_extra(self, current_tarot: int) -> int:
        if not self.tarot_enabled:
            return 0
        weights = TAROT_AFTER_THREE_WEIGHTS.get(current_tarot)
        if weights is None:
            return 0
        return random.choices(range(len(weights)), weights=weights)[0]

    def _draw_tarot_card(self) -> Card | None:
        if not self.tarot_deck:
            return None
        weights = [TAROT_WEIGHTS.get(card.id, 1) for card in self.tarot_deck]
        card = random.choices(self.tarot_deck, weights=weights, k=1)[0]
        self.tarot_deck.remove(card)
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

    def _ensure_turn(self, side: str) -> None:
        if self.game_over:
            raise GameError("Игра уже закончена.")
        if side != self.current_player:
            raise GameError("Сейчас не ваш ход.")

    def _advance_turn(self) -> None:
        if self.all_slots_filled():
            self._finish_game()
            return

        next_player = other_side(self.current_player)
        if not self.has_pieces(next_player):
            if not self.has_pieces(self.current_player):
                self._finish_game()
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

        white_hand = best_hand(white_cards)
        black_hand = best_hand(black_cards)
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

        self.result = {
            "winner": winner,
            "white": {
                "name": white_hand["name"],
                "display_name": white_name,
                "cards": combination_cards(white_hand["cards"], white_hand["score"]),
            },
            "black": {
                "name": black_hand["name"],
                "display_name": black_name,
                "cards": combination_cards(black_hand["cards"], black_hand["score"]),
            },
        }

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
            return targets

        for offset in ADJACENT_OFFSETS:
            target = (origin[0] + offset[0], origin[1] + offset[1])
            if self._in_bounds(target) and not self._is_occupied(target, piece_id):
                targets.append(target)
        return targets

    def has_any_action(self, side: str) -> bool:
        if not self.has_pieces(side):
            return False
        if f"{side}_castle" in self.pieces:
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
