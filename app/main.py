from __future__ import annotations

import asyncio
import json
import random
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .game import Game, GameError, other_side

app = FastAPI(title="Sex3 Poker Dvor Server")


@dataclass
class ClientSession:
    websocket: WebSocket
    side: str | None = None
    game_id: str | None = None
    queued: bool = False


@dataclass
class GameRoom:
    room_id: str
    game: Game
    sessions: dict[str, ClientSession] = field(default_factory=dict)


sessions: dict[int, ClientSession] = {}
matchmaking_queue: list[ClientSession] = []
games: dict[str, GameRoom] = {}
state_lock = asyncio.Lock()
turn_lock = asyncio.Lock()


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "queue": len(matchmaking_queue),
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
            if message_type == "find_match":
                await _handle_find_match(session)
            elif message_type == "cancel_search":
                await _handle_cancel_search(session)
            elif message_type == "resign":
                await _handle_resign(session)
            elif message_type == "action":
                await _handle_action(session, message)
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


async def _handle_find_match(session: ClientSession) -> None:
    opponent_to_notify: ClientSession | None = None
    match_pairs: list[tuple[ClientSession, str]] = []
    room_for_match: GameRoom | None = None
    should_wait = False

    async with state_lock:
        # Повторный поиск во время матча = выйти из старого матча.
        if session.game_id is not None:
            opponent_to_notify = _detach_from_game_locked(session)

        if session.queued:
            should_wait = True
        else:
            session.queued = True
            matchmaking_queue.append(session)

            if len(matchmaking_queue) >= 2:
                first = matchmaking_queue.pop(0)
                second = matchmaking_queue.pop(0)
                room_for_match = _create_match_locked(first, second)
                match_pairs = [
                    (first, first.side or "white"),
                    (second, second.side or "black"),
                ]
            else:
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
        await _send(session, {"type": "searching"})


async def _handle_cancel_search(session: ClientSession) -> None:
    opponent_to_notify: ClientSession | None = None
    async with state_lock:
        if session.queued:
            try:
                matchmaking_queue.remove(session)
            except ValueError:
                pass
            session.queued = False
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

    payloads = {
        side: room.game.state_for(side)
        for side in room.sessions
    }
    for side, player in list(room.sessions.items()):
        await _send(player, {"type": "state", "state": payloads[side]})


async def _handle_disconnect(session: ClientSession) -> None:
    opponent_to_notify: ClientSession | None = None
    async with state_lock:
        if session.queued:
            try:
                matchmaking_queue.remove(session)
            except ValueError:
                pass
            session.queued = False
        if session.game_id is not None:
            opponent_to_notify = _detach_from_game_locked(session)

    if opponent_to_notify is not None:
        await _send(opponent_to_notify, {"type": "opponent_left"})

    sessions.pop(id(session.websocket), None)


def _create_match_locked(first: ClientSession, second: ClientSession) -> GameRoom:
    sides = ["white", "black"]
    random.shuffle(sides)
    first.side, second.side = sides[0], sides[1]
    first.queued = False
    second.queued = False

    room_id = uuid4().hex
    room = GameRoom(
        room_id=room_id,
        game=Game(),
        sessions={first.side: first, second.side: second},
    )
    first.game_id = room_id
    second.game_id = room_id
    games[room_id] = room
    return room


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
