from __future__ import annotations

from .poker import Card

# Карты таро: (id, вес). Частые карты имеют больший вес, редкие — меньший.
TAROT_DEFINITIONS = [
    ("tarot_fool", 2.0),
    ("tarot_magician", 2.0),
    ("tarot_high_priestess", 3.0),
    ("tarot_empress", 0.6),
    ("tarot_emperor", 0.3),
    ("tarot_hierophant", 2.0),
    ("tarot_lovers", 2.0),
    ("tarot_chariot", 15.0),
    ("tarot_justice", 3.0),
    ("tarot_hermit", 3.0),
    ("tarot_wheel", 2.0),
    ("tarot_strength", 9.0),
    ("tarot_hanged_man", 2.0),
    ("tarot_death", 9.0),
    ("tarot_temperance", 3.0),
    ("tarot_devil", 3.0),
    ("tarot_tower", 9.0),
    ("tarot_star", 9.0),
    ("tarot_moon", 9.0),
    ("tarot_sun", 9.0),
    ("tarot_judgement", 3.0),
    ("tarot_world", 0.1),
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
    "tarot_temperance",
    "tarot_world",
}

# Постоянные эффекты: существуют в единственном экземпляре, пока лежат на поле
# или активны рядом со столом; после исчезновения снова доступны для выпадения.
PERSISTENT_TAROT_IDS = {
    "tarot_fool",
    "tarot_justice",
    "tarot_hermit",
    "tarot_temperance",
}


def build_tarot_deck() -> list[Card]:
    return [Card(tarot_id, 0, "t", "tarot") for tarot_id, _weight in TAROT_DEFINITIONS]
