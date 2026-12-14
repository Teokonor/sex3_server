from __future__ import annotations

from .poker import Card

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
