from __future__ import annotations

import asyncio
import json
import random
from dataclasses import dataclass, field
from datetime import datetime
from uuid import uuid4

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .game import Game, GameError, normalize_settings, other_side, settings_error
from .replays import get_replay, list_replays, save_replay

app = FastAPI(title="Sex3 Poker Dvor Server")


@dataclass
class ClientSession:
    websocket: WebSocket
    side: str | None = None
    game_id: str | None = None
    nickname: str = "Игрок"
    queued: bool = False
    queue_role: str | None = None
    settings: dict = field(default_factory=dict)


@dataclass
class GameRoom:
    room_id: str
    game: Game
    sessions: dict[str, ClientSession] = field(default_factory=dict)
    started_at: datetime = field(default_factory=datetime.now)
    initial_state: dict = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)
    replay_saved: bool = False


sessions: dict[int, ClientSession] = {}
waiting_creators: list[ClientSession] = []
waiting_finders: list[ClientSession] = []
games: dict[str, GameRoom] = {}
state_lock = asyncio.Lock()
turn_lock = asyncio.Lock()


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "creators": len(waiting_creators),
        "finders": len(waiting_finders),
        "queue": len(waiting_creators) + len(waiting_finders),
        "games": len(games),
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    session = ClientSession(websocket=websocket)
    sessions[id(websocket)] = session
    await _send(session, {"type": "hello"})

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await _send(session, {"type": "error", "message": "Некорректный JSON."})
                continue

            if not isinstance(message, dict):
                await _send(session, {"type": "error", "message": "Ожидался объект команды."})
                continue

            message_type = message.get("type")
            if message_type == "create_match":
                await _handle_create_match(
                    session,
                    message.get("settings"),
                    message.get("nickname"),
                )
            elif message_type == "find_match":
                await _handle_find_match(session, message.get("nickname"))
            elif message_type == "cancel_search":
                await _handle_cancel_search(session)
            elif message_type == "resign":
                await _handle_resign(session)
            elif message_type == "action":
                await _handle_action(session, message)
            elif message_type == "list_replays":
                await _send(session, {"type": "replays", "items": list_replays()})
            elif message_type == "get_replay":
                replay = get_replay(str(message.get("id", "")))
                if replay is None:
                    await _send(session, {"type": "error", "message": "Повтор не найден."})
                else:
                    await _send(session, {"type": "replay", "replay": replay})
            elif message_type == "ping":
                await _send(session, {"type": "pong"})
            else:
                await _send(session, {"type": "error", "message": "Неизвестная команда."})
    except WebSocketDisconnect:
        pass
    except Exception:
        # Клиент мог отвалиться между кадрами — просто освобождаем его слот.
        pass
    finally:
        await _handle_disconnect(session)


async def _handle_create_match(
    session: ClientSession,
    raw_settings: object,
    nickname: object = None,
) -> None:
    """Создатель ждёт в отдельной очереди; его настройки применяются к партии."""
    if nickname is not None:
        session.nickname = str(nickname)
    normalized = normalize_settings(raw_settings)
    error = settings_error(normalized)
    if error:
        await _send(session, {"type": "error", "message": error})
        return

    opponent_to_notify: ClientSession | None = None
    match_pairs: list[tuple[ClientSession, str]] = []
    room_for_match: GameRoom | None = None
    should_wait = False

    async with state_lock:
        # Повторный поиск/создание во время матча = выйти из старого матча.
        if session.game_id is not None:
            opponent_to_notify = _detach_from_game_locked(session)

        _remove_from_queues_locked(session)
        session.settings = normalized

        finder = waiting_finders.pop(0) if waiting_finders else None
        if finder is not None:
            room_for_match = _create_match_locked(session, finder, session.settings)
            match_pairs = [
                (session, session.side or "white"),
                (finder, finder.side or "black"),
            ]
        else:
            session.queued = True
            session.queue_role = "creator"
            waiting_creators.append(session)
            should_wait = True

    if opponent_to_notify is not None:
        await _send(opponent_to_notify, {"type": "opponent_left"})

    if room_for_match is not None:
        for player, side in match_pairs:
            await _send(
                player,
                {
                    "type": "match_found",
                    "state": room_for_match.game.state_for(side),
                },
            )
        return

    if should_wait:
        await _send(session, {"type": "searching", "role": "creator"})


async def _handle_find_match(session: ClientSession, nickname: object = None) -> None:
    """Игрок ищет уже созданный и ожидающий матч."""
    if nickname is not None:
        session.nickname = str(nickname)
    opponent_to_notify: ClientSession | None = None
    match_pairs: list[tuple[ClientSession, str]] = []
    room_for_match: GameRoom | None = None
    should_wait = False

    async with state_lock:
        if session.game_id is not None:
            opponent_to_notify = _detach_from_game_locked(session)

        _remove_from_queues_locked(session)
        creator = waiting_creators[0] if waiting_creators else None
        if creator is not None:
            waiting_creators.pop(0)
            room_for_match = _create_match_locked(creator, session, creator.settings)
            match_pairs = [
                (creator, creator.side or "white"),
                (session, session.side or "black"),
            ]
        else:
            session.queued = True
            session.queue_role = "finder"
            waiting_finders.append(session)
            should_wait = True

    if opponent_to_notify is not None:
        await _send(opponent_to_notify, {"type": "opponent_left"})

    if room_for_match is not None:
        for player, side in match_pairs:
            await _send(
                player,
                {
                    "type": "match_found",
                    "state": room_for_match.game.state_for(side),
                },
            )
        return

    if should_wait:
        await _send(session, {"type": "searching", "role": "finder"})


async def _handle_cancel_search(session: ClientSession) -> None:
    opponent_to_notify: ClientSession | None = None
    async with state_lock:
        _remove_from_queues_locked(session)
        if session.game_id is not None:
            opponent_to_notify = _detach_from_game_locked(session)

    if opponent_to_notify is not None:
        await _send(opponent_to_notify, {"type": "opponent_left"})


async def _handle_action(session: ClientSession, message: dict) -> None:
    async with turn_lock:
        await _handle_action_locked(session, message)


async def _handle_resign(session: ClientSession) -> None:
    async with turn_lock:
        if session.game_id is None or session.side is None:
            await _send(session, {"type": "error", "message": "Вы не в матче."})
            return

        room = games.get(session.game_id)
        if room is None:
            await _send(session, {"type": "error", "message": "Матч не найден."})
            return

        try:
            room.game.resign(session.side)
        except GameError as error:
            await _send(session, {"type": "error", "message": str(error)})
            return

        _record_room_action(room, session.side, "resign", {"type": "action", "action": "resign"})

        opponent_side = other_side(session.side)
        opponent_session = room.sessions.get(opponent_side)
        opponent_state = (
            room.game.state_for(opponent_side)
            if opponent_session is not None
            else None
        )

        # Завершённый матч больше не нужен: игрок вышел, соперник может искать новый.
        games.pop(room.room_id, None)
        for player in room.sessions.values():
            player.game_id = None
            player.side = None

        if opponent_session is not None and opponent_state is not None:
            await _send(
                opponent_session,
                {"type": "state", "state": opponent_state},
            )
        await _send(session, {"type": "resigned"})


async def _handle_action_locked(session: ClientSession, message: dict) -> None:
    if session.game_id is None or session.side is None:
        await _send(session, {"type": "error", "message": "Вы не в матче."})
        return

    room = games.get(session.game_id)
    if room is None:
        await _send(session, {"type": "error", "message": "Матч не найден."})
        return

    action = message.get("action")
    try:
        if action == "move":
            piece = str(message.get("piece", ""))
            target_raw = message.get("to")
            if not isinstance(target_raw, list) or len(target_raw) != 2:
                raise GameError("Некорректная целевая клетка.")
            target = (int(target_raw[0]), int(target_raw[1]))
            room.game.move(session.side, piece, target)
        elif action == "special":
            slot = int(message.get("slot", -1))
            room.game.use_special(session.side, slot)
        elif action == "tarot_choice":
            room.game.apply_tarot_choice(session.side, message)
        elif action == "tic_tac_toe":
            room.game.tic_tac_toe(session.side, int(message.get("cell", -1)))
        elif action == "debug_tarot":
            cell_raw = message.get("cell")
            if not isinstance(cell_raw, list) or len(cell_raw) != 2:
                raise GameError("Некорректная клетка.")
            room.game.debug_replace_tarot(
                (int(cell_raw[0]), int(cell_raw[1])),
                str(message.get("tarot", "")),
            )
        elif action == "rotate":
            step = int(message.get("step", 0))
            room.game.rotate(session.side, step)
        elif action == "collect":
            room.game.collect(session.side)
        elif action == "skip":
            room.game.skip(session.side)
        else:
            raise GameError("Неизвестное действие.")
    except (GameError, ValueError, TypeError) as error:
        await _send(session, {"type": "error", "message": str(error)})
        return

    if action != "debug_tarot":
        _record_room_action(room, session.side, str(action), message)

    payloads = {
        side: room.game.state_for(side)
        for side in room.sessions
    }
    for side, player in list(room.sessions.items()):
        await _send(player, {"type": "state", "state": payloads[side]})


async def _handle_disconnect(session: ClientSession) -> None:
    opponent_to_notify: ClientSession | None = None
    async with state_lock:
        _remove_from_queues_locked(session)
        if session.game_id is not None:
            opponent_to_notify = _detach_from_game_locked(session)

    if opponent_to_notify is not None:
        await _send(opponent_to_notify, {"type": "opponent_left"})

    sessions.pop(id(session.websocket), None)


def _create_match_locked(
    creator: ClientSession,
    finder: ClientSession,
    settings: dict,
) -> GameRoom:
    sides = ["white", "black"]
    random.shuffle(sides)
    creator.side, finder.side = sides[0], sides[1]
    _remove_from_queues_locked(creator)
    _remove_from_queues_locked(finder)

    room_id = uuid4().hex
    nicknames = {
        creator.side: creator.nickname,
        finder.side: finder.nickname,
    }
    room = GameRoom(
        room_id=room_id,
        game=Game(settings=settings, nicknames=nicknames),
        sessions={creator.side: creator, finder.side: finder},
        started_at=datetime.now(),
    )
    room.initial_state = room.game.state_for("white")
    creator.game_id = room_id
    finder.game_id = room_id
    games[room_id] = room
    return room


def _remove_from_queues_locked(session: ClientSession) -> None:
    for queue in (waiting_creators, waiting_finders):
        try:
            queue.remove(session)
        except ValueError:
            pass
    session.queued = False
    session.queue_role = None


def _record_room_action(
    room: GameRoom,
    side: str,
    action: str,
    message: dict,
) -> None:
    if room.replay_saved:
        return
    payload = {
        key: value
        for key, value in message.items()
        if key not in ("type",)
    }
    room.events.append({
        "at": datetime.now().isoformat(timespec="milliseconds"),
        "side": side,
        "nickname": room.game.nicknames.get(side, ""),
        "action": action,
        "payload": payload,
        "state": room.game.state_for("white"),
    })
    if room.game.game_over:
        _persist_replay(room)


def _persist_replay(room: GameRoom) -> None:
    if room.replay_saved:
        return
    room.replay_saved = True
    try:
        save_replay(
            room.game,
            room.started_at,
            room.initial_state,
            room.events,
        )
    except Exception:
        # Запись повтора не должна ломать саму партию.
        pass


def _detach_from_game_locked(session: ClientSession) -> ClientSession | None:
    room = games.pop(session.game_id or "", None)
    opponent_session: ClientSession | None = None

    if room is not None:
        for side, player in room.sessions.items():
            player.game_id = None
            player.side = None
            if player is not session:
                opponent_session = player

    session.game_id = None
    session.side = None
    return opponent_session


async def _send(session: ClientSession, payload: dict) -> None:
    try:
        await session.websocket.send_json(payload)
    except Exception:
        # Окончательно чистим такого клиента при следующем disconnect.
        pass
