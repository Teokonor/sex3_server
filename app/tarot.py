from __future__ import annotations

from .poker import Card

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


def build_tarot_deck() -> list[Card]:
    return [Card(tarot_id, 0, "t", "tarot") for tarot_id, _weight in TAROT_DEFINITIONS]
