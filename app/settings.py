from __future__ import annotations

BOARD_SIZE_OPTIONS = (5, 6, 7)
CANNON_RANGE_OPTIONS = (2, 3)
SPECIAL_COUNT_MAX = 15
HANDS_PUBLIC = True  # Руки открыты. Логика итоговых комбинаций от этого не зависит.

# Настройки партии. Новые варианты правил добавляются сюда и в normalize_settings().
DEFAULT_SETTINGS = {
    "refill_mode": "immediate",
    "refill_delay": 4,
    "king_hp": 2,
    "castle_hp": None,
    "damage_mode": "action",
    "tarot_enabled": True,
    "board_size": 5,
    "community_slots": 5,
    "cannon_range": 2,
    "eliminate_count": 8,
    "protect_count": 8,
    "tarot_probabilities": [37, 10, 3, 0, 0],
    "tarot_refill_probabilities": [37, 10, 3, 0, 0],
    "tarot_spawn_mode": "count",
    "tarot_cell_probability": 30,
    "clock_start": 180,
    "clock_increment": 10,
    "clock_control_enabled": False,
    "clock_control_move": 40,
    "clock_control_bonus": 400,
    "lunar_cards_mode": "deck",
    "lunar_energy": 4,
    "hand_mode": "holdem",
    "draw_choice_count": 6,
}
REFILL_MODES = ("immediate", "after_three")
DAMAGE_MODES = ("move", "action", "both")
TAROT_SPAWN_MODES = ("count", "per_cell")
LUNAR_CARD_MODES = ("deck", "hand")
HAND_MODES = ("holdem", "draw")
DRAW_CHOICE_COUNTS = (3, 4, 5, 6, 7, 8)
HP_MIN = 1
HP_MAX_CHOICE = 10
COMMUNITY_SLOTS_OPTIONS = (5, 6, 7)
DEFAULT_TAROT_PROBABILITIES = [37, 10, 3, 0, 0]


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
        lunar_mode = raw.get("lunar_cards_mode")
        if lunar_mode in LUNAR_CARD_MODES:
            settings["lunar_cards_mode"] = lunar_mode
        if "lunar_energy" in raw:
            settings["lunar_energy"] = _normalize_clock_int(
                raw["lunar_energy"], DEFAULT_SETTINGS["lunar_energy"], 0, 20
            )
        hand_mode = raw.get("hand_mode")
        if hand_mode in HAND_MODES:
            settings["hand_mode"] = hand_mode
        if "draw_choice_count" in raw:
            settings["draw_choice_count"] = _normalize_choice(
                raw["draw_choice_count"],
                DRAW_CHOICE_COUNTS,
                DEFAULT_SETTINGS["draw_choice_count"],
            )
    return settings


def settings_error(settings: dict) -> str:
    board_size = int(settings["board_size"])
    if settings.get("hand_mode", "holdem") == "draw":
        # На поле n×n - 4 стартовые клетки, плюс по draw_choice_count карт каждому.
        required = board_size * board_size - 4 + 2 * int(settings["draw_choice_count"])
    else:
        required = board_size * board_size + 8
    available = 52
    if settings.get("lunar_cards_mode", "deck") == "deck":
        available += int(settings["eliminate_count"]) + int(settings["protect_count"])
    if available < required:
        return (
            f"Некорректные настройки: для поля {board_size}×{board_size} нужно "
            f"минимум {required} карт в основной колоде, сейчас {available}."
        )
    return ""
