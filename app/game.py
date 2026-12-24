from __future__ import annotations

import random
import time

from .board import (
    ADJACENT_OFFSETS,
    BISHOP_DIRECTIONS,
    CASTLE_DIRECTION_ORDER,
    KNIGHT_OFFSETS,
    QUEEN_DIRECTIONS,
    ROOK_DIRECTIONS,
    WALL_ORIENTATIONS,
    cannon_protected_cells,
    hanged_man_wall_segments,
    wall_blocks_step,
    wall_path_clear,
    wall_segments,
)
from .deck import RANK_FILE, SUIT_FILE, SUITS, build_deck, build_special_cards
from .tarot import (
    PERSISTENT_TAROT_IDS,
    TAROT_DEFINITIONS,
    TAROT_WEIGHTS,
    UNIQUE_TAROT_IDS,
    build_tarot_deck,
)
from .poker import (
    Card,
    best_hand,
    compare_scores,
    is_decided_by_kicker,
)
from .settings import HANDS_PUBLIC, normalize_settings, settings_error


class GameError(Exception):
    pass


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
        self.initial_snapshot: dict = {}
        self._setup_new_game(allow_hierophant=False)
        self.initial_snapshot = self._snapshot_state()

    def _setup_new_game(self, allow_hierophant: bool = True) -> None:
        """Инициализирует новую партию с текущими настройками.

        При Magician вызывается повторно: история матча и initial_snapshot
        (первая раздача для Hierophant) не затрагиваются.
        """
        self.community_slots = int(self.settings["community_slots"])
        self.refill_delay = int(self.settings["refill_delay"])
        self.pending_refills: dict[int, int] = {}
        self.move_log: list[dict] = []
        self.fool_active = False
        self.justice_active = False
        self.hermit_active = False
        self.temperance_active = False
        self.active_tarots: list[str] = []
        self.pending_tarot: dict | None = None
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
        self.lunar_cards_mode = str(self.settings["lunar_cards_mode"])
        lunar_energy = int(self.settings["lunar_energy"])
        self.lunar_energy = {"white": lunar_energy, "black": lunar_energy}
        self.hand_mode = str(self.settings["hand_mode"])
        self.draw_choice_count = int(self.settings["draw_choice_count"])
        self.phase = "draw" if self.hand_mode == "draw" else "play"
        self.draw_remaining = 60.0 if self.phase == "draw" else 0.0
        self.draw_options: dict[str, list[Card]] = {"white": [], "black": []}
        self.draw_selected: dict[str, list[int]] = {"white": [], "black": []}
        self.draw_confirmed: dict[str, bool] = {"white": False, "black": False}
        self.discard: list[Card] = []

        self.deck = build_deck()
        random.shuffle(self.deck)

        self.hands: dict[str, list[Card]] = {"white": [], "black": []}
        if self.hand_mode == "draw":
            for _ in range(self.draw_choice_count):
                self.draw_options["black"].append(self.deck.pop())
                self.draw_options["white"].append(self.deck.pop())
        else:
            self.hands["black"].append(self.deck.pop())
            self.hands["white"].append(self.deck.pop())
            self.hands["black"].append(self.deck.pop())
            self.hands["white"].append(self.deck.pop())

        # Специальные карты не раздаются на руку, но участвуют в поле и колоде.
        if self.lunar_cards_mode == "deck":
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
        self._fill_board_cells(available_cells, allow_hierophant=allow_hierophant)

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
        self.justice_active = False
        self.hermit_active = False
        self.temperance_active = False
        self.active_tarots: list[str] = []
        self.pending_tarot: dict | None = None
        self.walls: set[tuple[str, int, int]] = set()
        self.empress: dict | None = None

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
            "temperance_active": self.temperance_active,
            "justice_active": self.justice_active,
            "hermit_active": self.hermit_active,
            "active_tarots": list(self.active_tarots),
            "move_log": [dict(entry) for entry in self.move_log],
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
            "lunar_energy": dict(self.lunar_energy),
            "phase": self.phase,
            "draw_remaining": self.draw_remaining,
            "draw_options": {
                side: list(cards) for side, cards in self.draw_options.items()
            },
            "draw_selected": {
                side: list(values) for side, values in self.draw_selected.items()
            },
            "draw_confirmed": dict(self.draw_confirmed),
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
        self.temperance_active = snapshot.get("temperance_active", False)
        self.justice_active = snapshot["justice_active"]
        self.hermit_active = snapshot["hermit_active"]
        self.active_tarots = list(snapshot.get("active_tarots", []))
        self.move_log = [dict(entry) for entry in snapshot.get("move_log", [])]
        self.walls = set(snapshot["walls"])
        self.nicknames = dict(snapshot["nicknames"])
        self.clock_remaining = dict(snapshot["clock_remaining"])
        self.clock_move_counts = dict(snapshot["clock_move_counts"])
        self.clock_last_tick = time.monotonic()
        self.pending_refills = dict(snapshot["pending_refills"])
        self.lunar_energy = dict(snapshot["lunar_energy"])
        self.phase = str(snapshot.get("phase", "play"))
        self.draw_remaining = float(snapshot.get("draw_remaining", 0.0))
        self.draw_options = {
            side: list(cards)
            for side, cards in snapshot.get(
                "draw_options", {"white": [], "black": []}
            ).items()
        }
        self.draw_selected = {
            side: list(values)
            for side, values in snapshot.get(
                "draw_selected", {"white": [], "black": []}
            ).items()
        }
        self.draw_confirmed = dict(
            snapshot.get("draw_confirmed", {"white": False, "black": False})
        )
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

    def state_for(self, side: str, replay: bool = False) -> dict:
        opponent = other_side(side)
        draw_active = self.phase == "draw"
        payload = {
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
            "deck_cards": [
                card.to_dict() for card in self.deck if card.kind != "tarot"
            ],
            "discard_cards": [
                card.to_dict() for card in self.discard if card.kind != "tarot"
            ],
            "move_log": [dict(entry) for entry in self.move_log],
            "board_size": self.board_size,
            "cannon_range": self.cannon_range,
            "game_over": self.game_over,
            "settings": dict(self.settings),
            "lunar_mode": self.lunar_cards_mode,
            "lunar_energy": dict(self.lunar_energy),
            "pending_refills": {
                str(index): int(remaining)
                for index, remaining in self.pending_refills.items()
            },
            "community_auras": sorted(self.community_auras),
            "board_auras": sorted(self.board_auras),
            "active_tarots": list(self.active_tarots),
            "fool_active": self.fool_active,
            "temperance_active": self.temperance_active,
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
            "phase": self.phase,
            "hand_mode": self.hand_mode,
            "draw_choice_count": self.draw_choice_count,
            "draw_options": (
                {
                    draw_side: [
                        card.to_dict() for card in self.draw_options.get(draw_side, [])
                    ]
                    for draw_side in ("white", "black")
                }
                if draw_active
                else {"white": [], "black": []}
            ),
            "draw_selected": (
                list(self.draw_selected.get(side, [])) if draw_active else []
            ),
            "draw_confirmed": (
                bool(self.draw_confirmed.get(side, False)) if draw_active else False
            ),
            "draw_remaining": (
                max(0.0, float(self.draw_remaining)) if draw_active else 0.0
            ),
        }
        if replay and draw_active:
            payload["draw_selected_by_side"] = {
                draw_side: list(self.draw_selected.get(draw_side, []))
                for draw_side in ("white", "black")
            }
            payload["draw_confirmed_by_side"] = {
                draw_side: bool(self.draw_confirmed.get(draw_side, False))
                for draw_side in ("white", "black")
            }
        return payload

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

    def draw_toggle(self, side: str, index: int) -> None:
        if self.game_over:
            raise GameError("Игра уже закончена.")
        if self.phase != "draw":
            raise GameError("Фаза выбора карт уже завершена.")
        if side not in ("white", "black"):
            raise GameError("Неизвестная сторона.")
        if self.draw_confirmed.get(side, False):
            raise GameError("Вы уже подтвердили выбор.")
        options = self.draw_options.get(side, [])
        if index < 0 or index >= len(options):
            raise GameError("Некорректная карта для выбора.")
        selected = self.draw_selected[side]
        if index in selected:
            selected.remove(index)
        else:
            if len(selected) >= 2:
                raise GameError("Можно выбрать не более двух карт.")
            selected.append(index)

    def draw_confirm(self, side: str) -> None:
        if self.game_over:
            raise GameError("Игра уже закончена.")
        if self.phase != "draw":
            raise GameError("Фаза выбора карт уже завершена.")
        if side not in ("white", "black"):
            raise GameError("Неизвестная сторона.")
        if self.draw_confirmed.get(side, False):
            raise GameError("Вы уже подтвердили выбор.")
        if len(self.draw_selected.get(side, [])) != 2:
            raise GameError("Для подтверждения выберите ровно две карты.")
        self.draw_confirmed[side] = True
        if all(self.draw_confirmed.values()):
            self._finalize_draw_selection()

    def _finalize_draw_selection(self) -> None:
        if self.phase != "draw":
            return
        for side in ("white", "black"):
            options = self.draw_options.get(side, [])
            chosen: list[int] = []
            for index in self.draw_selected.get(side, []):
                if 0 <= index < len(options) and index not in chosen and len(chosen) < 2:
                    chosen.append(index)
            remaining = [i for i in range(len(options)) if i not in chosen]
            random.shuffle(remaining)
            while len(chosen) < 2 and remaining:
                chosen.append(remaining.pop())
            self.hands[side] = [options[i] for i in chosen]
            chosen_set = set(chosen)
            for index, card in enumerate(options):
                if index not in chosen_set:
                    self.discard.append(card)
        self.phase = "play"
        self.draw_remaining = 0.0
        self.draw_selected = {"white": [], "black": []}
        self.draw_confirmed = {"white": False, "black": False}
        self.draw_options = {"white": [], "black": []}
        self.clock_last_tick = time.monotonic()

    def _sync_draw_timer(self) -> bool:
        if self.game_over or self.phase != "draw":
            return False
        now = time.monotonic()
        elapsed = max(0.0, now - self.clock_last_tick)
        self.clock_last_tick = now
        self.draw_remaining = max(0.0, self.draw_remaining - elapsed)
        return self.draw_remaining <= 0.0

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
        target_index = self._cell_index(target)

        self.pending_refills.pop(target_index, None)
        self.pieces[piece_id] = target
        self._schedule_refill_for_vacated_cell(origin)

        self._append_move_log(
            side,
            "castle" if piece_id.endswith("_castle") else "king",
            "move",
            f"{self._cell_name(origin)}-{self._cell_name(target)}",
        )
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
        self._append_move_log(side, "castle", "rotate", "")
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
            # Сначала полностью применяется эффект таро, и только потом
            # наносится урон за действие на защищённой клетке.
            self.board[board_index] = None
            self.board_auras.discard(board_index)
            self._append_move_log(side, "king", "up", "")
            outcome = self._apply_tarot_effect(side, card.id)
            if outcome == "advance":
                self._damage_for_card_action(side, king_cell)
                self._advance_turn()
            elif outcome == "wait" and self.pending_tarot is not None:
                self.pending_tarot["damage_cell"] = [king_cell[0], king_cell[1]]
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
        self._append_move_log(side, "king", "up", "")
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
            return "reset"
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
            # Маг заново раздаёт поле, руки и сбрасывает стол, но сохраняет
            # текущие значения основного таймера (в дро таймер выбора снова 60 с).
            saved_remaining = dict(self.clock_remaining)
            saved_move_counts = dict(self.clock_move_counts)
            self._setup_new_game(allow_hierophant=True)
            self.clock_remaining = saved_remaining
            self.clock_move_counts = saved_move_counts
            self.clock_last_tick = time.monotonic()
            if self.phase == "draw":
                self.draw_remaining = 60.0
            return "reset"
        if effect == "death":
            opponent = other_side(side)
            self._apply_damage(opponent, f"{opponent}_king")
            return "advance"
        if effect == "strength":
            current = self.king_hp.get(side)
            if current is not None:
                self.king_hp[side] = current + 1
            return "advance"
        if effect == "temperance":
            self.temperance_active = True
            self._remember_active_tarot(tarot_id)
            return "advance"
        if effect == "world":
            self._force_finish(
                side,
                "tarot_world",
                "Правила изменены картой The World: мгновенная победа.",
            )
            return "stop"
        if effect == "judgement":
            if not self._has_active_persistent_tarot():
                return "advance"
            self.pending_tarot = {"side": side, "effect": "judgement", "tarot_id": tarot_id}
            return "wait"
        if effect == "star":
            if not self._has_community_card_target():
                return "advance"
        if effect in (
            "chariot", "wheel", "star", "moon", "devil", "sun", "tower", "hanged_man",
        ):
            if effect == "moon" and not self._has_moon_target():
                return "advance"
            if effect == "sun" and not self._has_sun_target():
                return "advance"
            if effect == "devil" and all(card is not None for card in self.community):
                return "advance"
            if effect == "wheel" and not any(
                card is not None
                and card.kind == "card"
                and index not in self.board_auras
                for index, card in enumerate(self.board)
            ):
                return "advance"
            self.pending_tarot = {"side": side, "effect": effect, "tarot_id": tarot_id}
            return "wait"
        return "advance"

    def _has_community_card_target(self) -> bool:
        return any(
            card is not None and card.kind == "card" and index not in self.community_auras
            for index, card in enumerate(self.community)
        )

    def _has_moon_target(self, exclude_index: int | None = None) -> bool:
        # The Moon работает и на картах, на которых стоят фигуры.
        return any(
            card is not None
            and index != exclude_index
            and index not in self.board_auras
            for index, card in enumerate(self.board)
        )

    def _has_sun_target(self) -> bool:
        return self._has_community_card_target()

    def _has_active_persistent_tarot(self) -> bool:
        return any(
            self._persistent_tarot_active(tarot_id)
            for tarot_id in PERSISTENT_TAROT_IDS
        )

    def tarot_playable_for_side(
        self, tarot_id: str, side: str, exclude_index: int | None = None
    ) -> bool:
        effect = tarot_id.removeprefix("tarot_")
        if effect in ("sun", "star"):
            return self._has_community_card_target()
        if effect == "moon":
            return self._has_moon_target(exclude_index=exclude_index)
        if effect == "death":
            return self.has_pieces(other_side(side))
        if effect == "judgement":
            return self._has_active_persistent_tarot()
        return True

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
            self._schedule_refill_for_vacated_cell(origin)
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
            board_cell = self.board[index]
            if board_cell is None or board_cell.kind != "card":
                raise GameError("На выбранной клетке нет обычной карты.")
            if index in self.board_auras:
                raise GameError("Нельзя обменять защищённую карту.")
            self.board[index] = hand[hand_index]
            self.board_auras.discard(index)
            hand[hand_index] = board_cell
        elif effect == "star":
            try:
                delta = int(payload.get("delta", 1))
            except (TypeError, ValueError):
                raise GameError("Некорректный выбор The Star.")
            if delta not in (1, -1):
                raise GameError("Некорректный выбор The Star.")
            target = str(payload.get("target", ""))
            if target != "community":
                raise GameError("The Star действует только на карты в столе.")
            slot = int(payload.get("slot", -1))
            if slot < 0 or slot >= len(self.community):
                raise GameError("Некорректная общая ячейка.")
            card = self.community[slot]
            if card is None or card.kind != "card":
                raise GameError("В выбранной ячейке нет обычной карты.")
            if slot in self.community_auras:
                raise GameError("Защищённую карту нельзя изменить.")
            self.community[slot] = self._adjust_card_rank(card, delta)
        elif effect == "moon":
            cell = self._payload_cell(payload)
            index = self._cell_index(cell)
            card = self.board[index]
            if card is None:
                raise GameError("На выбранной клетке нет карты.")
            if index in self.board_auras:
                raise GameError("Нельзя сбросить защищённую карту.")
            self.discard.append(card)
            self.board[index] = None
            self.board_auras.discard(index)
            self.pending_refills.pop(index, None)
            if self.settings["refill_mode"] == "immediate":
                self.pending_refills[index] = self.refill_delay
        elif effect == "judgement":
            active_id = str(payload.get("tarot_id", ""))
            flag_name = {
                "tarot_fool": "fool_active",
                "tarot_justice": "justice_active",
                "tarot_hermit": "hermit_active",
                "tarot_temperance": "temperance_active",
            }.get(active_id)
            if flag_name is None or not getattr(self, flag_name, False):
                raise GameError("Эта постоянная карта таро не активна.")
            setattr(self, flag_name, False)
            if active_id in self.active_tarots:
                self.active_tarots.remove(active_id)
        elif effect == "sun":
            suit = str(payload.get("suit", ""))
            if suit not in SUITS:
                raise GameError("Некорректная масть.")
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
            orientation = str(payload.get("orientation", "vertical"))
            self._place_wall(point, orientation)
        elif effect == "hanged_man":
            point_raw = payload.get("point")
            if not isinstance(point_raw, list) or len(point_raw) != 2:
                raise GameError("Некорректная точка области.")
            point = (int(point_raw[0]), int(point_raw[1]))
            segments = hanged_man_wall_segments(point, self.board_size)
            if not segments:
                raise GameError(
                    "Точка должна быть внутри поля, чтобы отделить ровно 4 клетки."
                )
            self.walls.update(segments)
        else:
            raise GameError("Неизвестный эффект таро.")

        self.pending_tarot = None
        damage_cell = pending.get("damage_cell")
        if damage_cell is not None:
            self._damage_for_card_action(
                side, (int(damage_cell[0]), int(damage_cell[1]))
            )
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

    def _fill_board_cells(
        self,
        cells: list[tuple[int, int]],
        allow_hierophant: bool = True,
    ) -> None:
        """Заполняет указанные клетки таро и обычными картами.

        Используется как при стартовой раздаче, так и при The High Priestess
        и The Magician: таро спавнятся по тем же вероятностям и правилам.
        """
        cells = list(cells)
        random.shuffle(cells)
        if self.tarot_enabled:
            if self.tarot_spawn_mode == "per_cell":
                chance = self.tarot_cell_probability / 100.0
                for cell in cells:
                    if random.random() < chance:
                        card = self._draw_tarot_card(allow_hierophant=allow_hierophant)
                        if card is not None:
                            self.board[self._cell_index(cell)] = card
            else:
                for cell in cells:
                    current_tarot = self._tarot_on_board()
                    chance = self._tarot_spawn_chance(
                        current_tarot, self.tarot_probabilities
                    )
                    if random.random() >= chance:
                        break
                    card = self._draw_tarot_card(allow_hierophant=allow_hierophant)
                    if card is None:
                        break
                    self.board[self._cell_index(cell)] = card

        for cell in cells:
            index = self._cell_index(cell)
            if self.board[index] is None:
                card = self._draw_main_card()
                if card is not None:
                    self.board[index] = card

    def _refill_field_from_pool(self) -> None:
        self.pending_refills.clear()
        self.board_auras.clear()
        for index, card in enumerate(self.board):
            if card is not None:
                if card.kind == "card":
                    self.discard.append(card)
                self.board[index] = None

        occupied = set(self.pieces.values())
        free_cells = [
            (index % self.board_size, index // self.board_size)
            for index in range(self.board_size * self.board_size)
            if (index % self.board_size, index // self.board_size) not in occupied
        ]
        # The High Priestess заполняет поле так же, как стартовая раздача:
        # с таро по вероятностям старта (tarot_probabilities).
        self._fill_board_cells(free_cells, allow_hierophant=True)

    def _cell_name(self, cell: tuple[int, int]) -> str:
        x, y = cell
        return f"{chr(65 + x)}{self.board_size - y}"

    def _append_move_log(
        self, side: str, piece: str, kind: str, text: str
    ) -> None:
        self.move_log.append({
            "side": side,
            "piece": piece,
            "kind": kind,
            "text": text,
        })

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
        self._mark_tarot_drawn(tarot_id)

    def use_special(self, side: str, payload: dict) -> None:
        self._ensure_turn(side)
        king_id = f"{side}_king"
        if king_id not in self.pieces:
            raise GameError("У вас больше нет фигуры.")

        king_cell = self.pieces[king_id]
        hand_mode = self.lunar_cards_mode == "hand"
        if hand_mode:
            kind = str(payload.get("kind", ""))
            if kind not in ("eliminate", "protect"):
                raise GameError("Некорректная лунная карта.")
            if int(self.lunar_energy.get(side, 0)) <= 0:
                raise GameError("Лунная энергия закончилась.")
            source_index = -1
            source_card = None
        else:
            source_index = self._cell_index(king_cell)
            source_card = self.board[source_index]
            if source_card is None or source_card.kind not in ("eliminate", "protect"):
                raise GameError("Под фигурой нет особой карты.")
            kind = source_card.kind

        has_slot = "slot" in payload
        has_cell = "cell" in payload
        has_random = payload.get("random_field") is True
        if sum((has_slot, has_cell, has_random)) != 1:
            raise GameError("Выберите ровно одну цель для особой карты.")

        if has_random:
            if kind != "eliminate":
                raise GameError("Защиту нельзя применить случайным удалением.")
            self._eliminate_random_field(source_index)
        elif has_cell:
            cell_raw = payload.get("cell")
            if not isinstance(cell_raw, list) or len(cell_raw) != 2:
                raise GameError("Некорректная целевая клетка.")
            cell = (int(cell_raw[0]), int(cell_raw[1]))
            if not self._in_bounds(cell):
                raise GameError("Клетка за пределами поля.")
            index = self._cell_index(cell)
            if not hand_mode and index == source_index:
                raise GameError("Нельзя выбрать карту под фигурой.")
            target_card = self.board[index]
            if target_card is None:
                raise GameError("На выбранной клетке нет карты.")

            if kind == "protect":
                if index in self.board_auras:
                    raise GameError("Эта карта уже защищена.")
                self.board_auras.add(index)
            else:
                if index not in self.board_auras:
                    raise GameError(
                        "Удалить с поля можно только защищённую карту. "
                        "Для обычных карт используйте случайное удаление трёх."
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

            if kind == "protect":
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

        if hand_mode:
            self.lunar_energy[side] = max(0, int(self.lunar_energy.get(side, 0)) - 1)
        else:
            self.discard.append(source_card)
            self.board[source_index] = None
            self.board_auras.discard(source_index)

        self._append_move_log(side, "king", "up", "")
        self._damage_for_card_action(side, king_cell)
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
            random.shuffle(empty_cells)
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

        random.shuffle(empty_cells)
        tarot_sequence_active = True
        for cell in empty_cells:
            index = self._cell_index(cell)
            self.board_auras.discard(index)
            if tarot_sequence_active:
                current_tarot = self._tarot_on_board()
                chance = self._tarot_spawn_chance(
                    current_tarot, self.tarot_refill_probabilities
                )
                if random.random() < chance:
                    card = self._draw_tarot_card()
                    if card is not None:
                        self.board[index] = card
                        continue
                tarot_sequence_active = False
            card = self._draw_main_card()
            if card is not None:
                self.board[index] = card

    def _draw_main_card(self) -> Card | None:
        if not self.deck and self.discard:
            self.deck = self.discard
            self.discard = []
            random.shuffle(self.deck)
        if not self.deck:
            return None
        return self.deck.pop()

    def _schedule_refill_for_vacated_cell(self, cell: tuple[int, int]) -> None:
        if self.settings["refill_mode"] != "immediate":
            return
        index = self._cell_index(cell)
        if self.board[index] is None:
            self.pending_refills[index] = self.refill_delay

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
                chance = self._tarot_spawn_chance(
                    current_tarot, self.tarot_probabilities
                )
        self.board_auras.discard(index)
        if random.random() < chance:
            card = self._draw_tarot_card()
            if card is not None:
                self.board[index] = card
                return
        card = self._draw_main_card()
        if card is not None:
            self.board[index] = card

    def _persistent_tarot_active(self, tarot_id: str) -> bool:
        return {
            "tarot_fool": self.fool_active,
            "tarot_justice": self.justice_active,
            "tarot_hermit": self.hermit_active,
            "tarot_temperance": self.temperance_active,
        }.get(tarot_id, False)

    def _is_tarot_blocked(self, tarot_id: str) -> bool:
        if tarot_id == "tarot_judgement":
            on_board = sum(
                1
                for card in self.board
                if card is not None
                and card.kind == "tarot"
                and card.id == "tarot_judgement"
            )
            return on_board >= 4
        if tarot_id in PERSISTENT_TAROT_IDS:
            if self._persistent_tarot_active(tarot_id):
                return True
            return any(
                card is not None
                and card.kind == "tarot"
                and card.id == tarot_id
                for card in self.board
            )
        if tarot_id in UNIQUE_TAROT_IDS:
            return tarot_id in self.used_unique_tarots
        return False

    def _tarot_weight_for(
        self, card: Card, allow_hierophant: bool = True
    ) -> float:
        if card.id == "tarot_hierophant" and not allow_hierophant:
            return 0.0
        if self._is_tarot_blocked(card.id):
            return 0.0
        return TAROT_WEIGHTS.get(card.id, 0.0)

    def _mark_tarot_drawn(self, tarot_id: str) -> None:
        if tarot_id in UNIQUE_TAROT_IDS and tarot_id not in PERSISTENT_TAROT_IDS:
            self.used_unique_tarots.add(tarot_id)

    def _draw_tarot_card(self, allow_hierophant: bool = True) -> Card | None:
        if not self.tarot_deck:
            return None
        weights = [
            self._tarot_weight_for(card, allow_hierophant)
            for card in self.tarot_deck
        ]
        if not any(weights):
            return None
        card = random.choices(self.tarot_deck, weights=weights, k=1)[0]
        self._mark_tarot_drawn(card.id)
        return card

    def _tarot_on_board(self) -> int:
        return sum(1 for card in self.board if card is not None and card.kind == "tarot")

    def _tarot_spawn_chance(
        self, current_tarot: int, probabilities: list[int]
    ) -> float:
        if not self.tarot_enabled or current_tarot < 0:
            return 0.0
        if current_tarot >= len(probabilities):
            return 0.0
        return max(0.0, min(1.0, sum(probabilities[current_tarot:]) / 100.0))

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
            "phase": self.phase,
            "draw_remaining": max(0.0, float(self.draw_remaining)),
        }

    def sync_clock(self) -> bool:
        if self.game_over:
            return False
        if self.phase == "draw":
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
        if self.phase != "play":
            raise GameError("Сначала выберите карты.")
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
        if not self.has_pieces(next_player):
            # Если у соперника не осталось фигур, пат не объявляется:
            # оставшийся игрок продолжает ходить сам и завершает партию.
            if not self.has_pieces(self.current_player):
                self._finish_stalemate_draw(self.current_player, next_player)
                return
            if not self.has_any_action(self.current_player):
                self._finish_pat_draw()
            return
        if not self.has_any_action(next_player):
            # У игрока есть фигура (король), но нет ни одного доступного
            # действия — это пат, ничья.
            self._finish_pat_draw()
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
            magician_active=self.temperance_active,
        )
        black_hand = best_hand(
            black_cards,
            flush_by_color=self.justice_active,
            skip_straight_gap=self.hermit_active,
            magician_active=self.temperance_active,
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

    def _finish_pat_draw(self) -> None:
        self._force_draw(
            "stalemate",
            "Ничья: пат — у игрока есть фигура, но нет доступных ходов.",
        )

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

        return cannon_protected_cells(
            self.pieces[castle_id],
            self.castle_directions.get(castle_id, "nw"),
            self.cannon_range,
            self.walls,
            self.board_size,
        )

    def movement_mode(self, piece_id: str) -> str:
        card = self.card_under_piece(piece_id)
        if card is None:
            return "adjacent"
        return {
            11: "knight",
            12: "queen",
            13: "bishop",
            14: "rook",
        }.get(card.rank, "adjacent")

    def _place_wall(self, point: tuple[int, int], orientation: str) -> None:
        if orientation not in WALL_ORIENTATIONS:
            raise GameError("Некорректная ориентация стенки.")
        gx, gy = point
        n = self.board_size
        if not (1 <= gx <= n - 1 and 1 <= gy <= n - 1):
            raise GameError("Центр стенки должен быть внутри поля.")

        self.walls.update(wall_segments(point, orientation, self.board_size))

    def _wall_path_clear(
        self, origin: tuple[int, int], target: tuple[int, int]
    ) -> bool:
        return wall_path_clear(self.walls, origin, target)

    def _wall_blocks_step(
        self, start: tuple[int, int], end: tuple[int, int]
    ) -> bool:
        return wall_blocks_step(self.walls, start, end)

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
        if self._has_lunar_action(side):
            return True
        if f"{side}_castle" in self.pieces and self.cannon_range == 2:
            return True
        if self.can_collect_for(side):
            return True
        for piece_id in (f"{side}_king", f"{side}_castle"):
            if piece_id in self.pieces and self.movement_targets(piece_id):
                return True
        return False

    def _has_lunar_action(self, side: str) -> bool:
        if self.lunar_cards_mode != "hand":
            return False
        if int(self.lunar_energy.get(side, 0)) <= 0:
            return False
        if f"{side}_king" not in self.pieces:
            return False
        return (
            any(card is not None for card in self.board)
            or any(card is not None for card in self.community)
        )

    def can_collect_for(self, side: str) -> bool:
        king_id = f"{side}_king"
        if king_id not in self.pieces:
            return False
        king_cell = self.pieces[king_id]
        card = self.board[self._cell_index(king_cell)]
        if card is None:
            return False
        if card.kind == "tarot":
            return self.tarot_playable_for_side(
                card.id, side, exclude_index=self._cell_index(king_cell)
            )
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

        king_cell = self.pieces.get(king_id)
        castle_id = f"{side}_castle"
        self.pieces.pop(king_id, None)
        if king_cell is not None:
            self._schedule_refill_for_vacated_cell(king_cell)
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

        castle_cell = self.pieces.get(castle_id)
        self.pieces.pop(castle_id, None)
        self.castle_directions.pop(castle_id, None)
        if castle_cell is not None:
            self._schedule_refill_for_vacated_cell(castle_cell)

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
