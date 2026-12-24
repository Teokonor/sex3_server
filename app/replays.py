from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Sequence

REPLAY_DIR = Path(__file__).resolve().parent.parent / "replays"
INDEX_FILE = REPLAY_DIR / "index.json"
INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def describe_settings(settings: dict) -> str:
    refill = {
        "immediate": "после ухода фигуры с пустой клетки",
        "after_three": "после выкладывания третьей общей карты",
    }.get(str(settings.get("refill_mode")), str(settings.get("refill_mode")))
    damage = {
        "move": "только при входе на защищённую клетку",
        "action": "только при взятии или применении карты на защищённой клетке",
        "both": "при входе на защищённую клетку и при действии с картой на ней",
    }.get(str(settings.get("damage_mode")), str(settings.get("damage_mode")))
    hp_king = settings.get("king_hp")
    hp_castle = settings.get("castle_hp")
    hp_king_text = "неограниченно" if hp_king is None else str(hp_king)
    hp_castle_text = "неограниченно" if hp_castle is None else str(hp_castle)
    cannon = int(settings.get("cannon_range", 2))
    if cannon == 3:
        cannon_text = "3×3, пушка в центре, без поворота"
    else:
        cannon_text = "2×2, пушка в углу, с поворотом"

    tarot_lines: list[str] = []
    if settings.get("tarot_spawn_mode") == "per_cell":
        tarot_lines.append(
            "Таро: по клеткам, "
            f"шанс {int(settings.get('tarot_cell_probability', 30))}% на каждую клетку."
        )
    else:
        tarot_lines.append(
            "Вероятности таро на старте (1–5 карт): "
            f"{settings.get('tarot_probabilities', [30, 10, 3, 0, 0])}."
        )
        tarot_lines.append(
            (
                "Вероятности таро при обновлении после 3 общих карт (1–5 карт): "
                f"{settings.get('tarot_refill_probabilities', [30, 10, 3, 0, 0])}."
                if settings.get("refill_mode") == "after_three"
                else "Вероятности таро при обновлении не используются."
            )
        )

    lines = [
        "ПРАВИЛА ЭТОЙ ПАРТИИ",
        "",
        f"Поле: {int(settings.get('board_size', 5))}×{int(settings.get('board_size', 5))}.",
        f"Размер стола: {int(settings.get('community_slots', 5))}.",
        f"Восполнение пустых клеток: {refill}.",
        (
            f"Задержка обновления клетки: {int(settings.get('refill_delay', 1))} ход(ов)."
            if settings.get("refill_mode") == "immediate"
            else "Задержка обновления не используется."
        ),
        f"Нанесение урона: {damage}.",
        f"Карты таро: {'используются' if settings.get('tarot_enabled', True) else 'не используются'}.",
        *tarot_lines,
        f"Здоровье фигуры: {hp_king_text}.",
        f"Здоровье пушки: {hp_castle_text}.",
        f"Дальность пушки: {cannon_text}.",
        f"Карт ликвидации: {int(settings.get('eliminate_count', 8))}.",
        f"Карт защиты: {int(settings.get('protect_count', 8))}.",
        (
            "Карты в руке: дро, "
            f"{int(settings.get('draw_choice_count', 6))} карт на выбор, затем 2 в руку."
            if settings.get("hand_mode") == "draw"
            else "Карты в руке: холдем, по 2 карты сразу."
        ),
        f"Таймер: {int(settings.get('clock_start', 900)) // 60} мин + {int(settings.get('clock_increment', 10))} сек за ход.",
        (
            f"Контроль на {int(settings.get('clock_control_move', 40))}-м ходу: "
            f"+{int(settings.get('clock_control_bonus', 400))} сек."
            if settings.get("clock_control_enabled", True)
            else "Без дополнительного контроля времени."
        ),
        "",
        "Ходы по очереди. Фигура и пушка ходят на одну клетку; карта под фигурой",
        "может дать ход коня, слона, ладьи или ферзя. Пушка защищает свою зону.",
        "Пять общих карт слева заменяются картами из-под фигуры. В конце игры",
        "сравниваются покерные комбинации: 2 карты руки + 5 общих.",
        "Правила могут дополнительно меняться картами таро во время партии.",
    ]
    return "\n".join(lines)


def _safe_name(value: str) -> str:
    cleaned = INVALID_FILENAME.sub("_", str(value)).strip().rstrip(".")
    return cleaned or "player"


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="milliseconds")


def _read_index() -> list[dict]:
    try:
        data = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def _write_index(items: list[dict]) -> None:
    REPLAY_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_FILE.write_text(
        json.dumps(items, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def list_replays() -> list[dict]:
    items = _read_index()
    if not items:
        items = []
        for path in REPLAY_DIR.glob("*/*/*/*.json"):
            if path == INDEX_FILE:
                continue
            rel = path.relative_to(REPLAY_DIR).as_posix()
            payload: dict = {}
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass
            items.append({
                "id": rel,
                "started_at": str(payload.get("started_at", "")),
                "finished_at": str(payload.get("finished_at", "")),
                "white": str(payload.get("white", "")),
                "black": str(payload.get("black", "")),
                "result": str(payload.get("result_text", "")),
                "reason": str((payload.get("result") or {}).get("reason", "")),
            })
    items = [item for item in items if (REPLAY_DIR / str(item.get("id", ""))).is_file()]
    items.sort(key=lambda item: str(item.get("started_at", "")), reverse=True)
    return items


def get_replay(replay_id: str) -> dict | None:
    candidate = (REPLAY_DIR / replay_id).resolve()
    try:
        candidate.relative_to(REPLAY_DIR.resolve())
    except ValueError:
        return None
    if not candidate.is_file():
        return None
    try:
        data = json.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def collect_replay_stats() -> tuple[dict[str, dict[str, int]], int]:
    """Пересчитывает W/D/L игроков по всем файлам повторов.

    Возвращает статистику по именам игроков и количество обработанных
    файлов повторов. Elo здесь не затрагивается.
    """
    stats: dict[str, dict[str, int]] = {}
    scanned = 0
    if not REPLAY_DIR.exists():
        return stats, scanned
    for path in sorted(REPLAY_DIR.glob("*/*/*/*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        result = payload.get("result")
        if not isinstance(result, dict):
            continue
        winner = str(result.get("winner", ""))
        if winner not in ("white", "black", "draw"):
            continue
        scanned += 1
        white = str(payload.get("white", "")).strip()
        black = str(payload.get("black", "")).strip()
        for side, name in (("white", white), ("black", black)):
            if not name:
                continue
            bucket = stats.setdefault(
                name, {"wins": 0, "draws": 0, "losses": 0}
            )
            if winner == "draw":
                bucket["draws"] += 1
            elif winner == side:
                bucket["wins"] += 1
            else:
                bucket["losses"] += 1
    return stats, scanned


def save_replay(
    game,
    started_at: datetime,
    initial_state: dict,
    events: Sequence[dict],
) -> dict | None:
    if not initial_state:
        return None

    white = str(game.nicknames.get("white", "player"))
    black = str(game.nicknames.get("black", "player"))
    stamp = started_at.strftime("%Y-%m-%d %H-%M-%S") + f"-{started_at.microsecond // 1000:03d}"
    base_name = f"{stamp} {_safe_name(white)} vs {_safe_name(black)}"
    folder = REPLAY_DIR / started_at.strftime("%Y") / started_at.strftime("%m") / started_at.strftime("%d")
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / f"{base_name}.json"
    suffix = 1
    while path.exists():
        suffix += 1
        path = folder / f"{base_name} ({suffix}).json"

    relative = path.relative_to(REPLAY_DIR).as_posix()
    finished_at = datetime.now()
    result = game._result_payload() if game.result is not None else {}
    winner = str(result.get("winner", "")) if result else ""
    if winner in ("white", "black"):
        result_text = f"Победа: {game.nicknames.get(winner, winner)}"
    elif winner == "draw":
        result_text = "Ничья"
    else:
        result_text = "Не завершена"

    payload_events = []
    states = [initial_state]
    for event in events:
        serial = {
            "at": event.get("at", ""),
            "side": event.get("side", ""),
            "nickname": event.get("nickname", ""),
            "action": event.get("action", ""),
            "payload": event.get("payload", {}),
        }
        payload_events.append(serial)
        if isinstance(event.get("state"), dict):
            states.append(event["state"])

    payload = {
        "id": relative,
        "started_at": _iso(started_at),
        "finished_at": _iso(finished_at),
        "white": white,
        "black": black,
        "settings": dict(game.settings),
        "rules_text": describe_settings(game.settings),
        "initial_state": initial_state,
        "events": payload_events,
        "states": states,
        "result": result,
        "result_text": result_text,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    items = _read_index()
    items.append({
        "id": relative,
        "started_at": _iso(started_at),
        "finished_at": _iso(finished_at),
        "white": white,
        "black": black,
        "result": result_text,
        "reason": str(result.get("reason", "")) if result else "",
    })
    _write_index(items)
    return payload
