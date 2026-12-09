from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Sequence

HAND_NAMES = [
    "Старшая карта",
    "Пара",
    "Две пары",
    "Сет",
    "Стрит",
    "Флеш",
    "Фулл-хаус",
    "Каре",
    "Стрит-флеш",
]


@dataclass(frozen=True)
class Card:
    id: str
    rank: int
    suit: str
    kind: str = "card"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "rank": self.rank,
            "suit": self.suit,
            "kind": self.kind,
        }


def best_hand(
    cards: Sequence[Card],
    flush_by_color: bool = False,
    skip_straight_gap: bool = False,
    magician_active: bool = False,
) -> dict:
    cards = list(cards)
    minimum = 4 if magician_active else 5
    if len(cards) < minimum:
        return {"score": [], "name": "Нет комбинации", "cards": cards}

    best_score: list[int] | None = None
    best_cards: list[Card] = []

    if magician_active:
        for combo in combinations(cards, 4):
            score = _score_four(combo, flush_by_color, skip_straight_gap)
            if score and (best_score is None or compare_scores(score, best_score) > 0):
                best_score = score
                best_cards = list(combo)

    if len(cards) >= 5:
        for combo in combinations(cards, 5):
            score = _score_five(combo, flush_by_color, skip_straight_gap)
            if best_score is None or compare_scores(score, best_score) > 0:
                best_score = score
                best_cards = list(combo)

    if best_score is None:
        return {"score": [], "name": "Нет комбинации", "cards": cards}

    return {
        "score": best_score,
        "name": _hand_name(best_score),
        "cards": best_cards,
    }


def compare_scores(a: Sequence[int], b: Sequence[int]) -> int:
    for left, right in zip(a, b):
        if left > right:
            return 1
        if left < right:
            return -1
    if len(a) > len(b):
        return 1
    if len(a) < len(b):
        return -1
    return 0


def is_decided_by_kicker(winner_score: Sequence[int], loser_score: Sequence[int]) -> bool:
    if not winner_score or not loser_score:
        return False
    if winner_score[0] != loser_score[0]:
        return False

    category = winner_score[0]
    main_parts = {1: 1, 2: 2, 3: 1, 7: 1}.get(category, 0)
    if main_parts == 0:
        return False

    for index in range(1, 1 + main_parts):
        if winner_score[index] != loser_score[index]:
            return False

    return compare_scores(winner_score, loser_score) > 0


def combination_cards(cards: Sequence[Card], score: Sequence[int]) -> list[Card]:
    cards = list(cards)
    if not score:
        return cards

    category = score[0]
    if category == 0:
        best_rank = max(card.rank for card in cards)
        return [next(card for card in cards if card.rank == best_rank)]
    if category in (1, 3, 7):
        target_rank = score[1]
        return [card for card in cards if card.rank == target_rank]
    if category == 2:
        wanted = {score[1], score[2]}
        return [card for card in cards if card.rank in wanted]
    return cards


def _hand_name(score: Sequence[int]) -> str:
    if not score:
        return "Нет комбинации"
    if score[0] == 8 and score[1] == 14:
        return "Роял-флеш"
    return HAND_NAMES[score[0]]


def _score_four(
    cards: Sequence[Card],
    flush_by_color: bool = False,
    skip_straight_gap: bool = False,
) -> list[int]:
    """Оценка 4 карт для эффекта The Magician.

    Учитываются только стрит, флеш, стрит-флеш и роял-флеш.
    """
    ranks = sorted((card.rank for card in cards), reverse=True)
    suits = [card.suit for card in cards]

    if flush_by_color:
        flush = len({suit in ("h", "d") for suit in suits}) == 1
    else:
        flush = len(set(suits)) == 1
    unique_ranks = sorted(set(ranks), reverse=True)

    straight_high = 0
    if len(unique_ranks) == 4:
        if unique_ranks[0] - unique_ranks[3] == 3:
            straight_high = unique_ranks[0]
        elif unique_ranks == [14, 4, 3, 2]:
            straight_high = 4
        elif skip_straight_gap and unique_ranks[0] - unique_ranks[3] == 4:
            straight_high = unique_ranks[0]

    if straight_high and flush:
        return [8, straight_high]
    if flush:
        return [5, *ranks]
    if straight_high:
        return [4, straight_high]
    return []


def _score_five(
    cards: Sequence[Card],
    flush_by_color: bool = False,
    skip_straight_gap: bool = False,
) -> list[int]:
    ranks = sorted((card.rank for card in cards), reverse=True)
    suits = [card.suit for card in cards]

    if flush_by_color:
        flush = len({suit in ("h", "d") for suit in suits}) == 1
    else:
        flush = len(set(suits)) == 1
    unique_ranks = sorted(set(ranks), reverse=True)

    straight_high = 0
    if len(unique_ranks) == 5:
        if unique_ranks[0] - unique_ranks[4] == 4:
            straight_high = unique_ranks[0]
        elif unique_ranks == [14, 5, 4, 3, 2]:
            straight_high = 5
        elif skip_straight_gap and unique_ranks[0] - unique_ranks[4] == 5:
            straight_high = unique_ranks[0]

    counts: dict[int, int] = {}
    for rank in ranks:
        counts[rank] = counts.get(rank, 0) + 1

    groups = sorted(
        ((rank, count) for rank, count in counts.items()),
        key=lambda item: (item[1], item[0]),
        reverse=True,
    )

    if straight_high and flush:
        return [8, straight_high]

    if groups[0][1] == 4:
        return [7, groups[0][0], groups[1][0]]

    if groups[0][1] == 3 and groups[1][1] == 2:
        return [6, groups[0][0], groups[1][0]]

    if flush:
        return [5, *ranks]

    if straight_high:
        return [4, straight_high]

    if groups[0][1] == 3:
        return [3, groups[0][0], groups[1][0], groups[2][0]]

    if groups[0][1] == 2 and groups[1][1] == 2:
        return [2, groups[0][0], groups[1][0], groups[2][0]]

    if groups[0][1] == 2:
        return [1, groups[0][0], groups[1][0], groups[2][0], groups[3][0]]

    return [0, *ranks]
