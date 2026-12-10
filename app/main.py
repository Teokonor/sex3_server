from __future__ import annotations

import asyncio
import json
import random
from dataclasses import dataclass, field
from datetime import datetime
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import (
    create_user,
    elo_delta,
    get_user_by_token,
    get_user_by_username,
    issue_token,
    revoke_token,
    username_error,
    verify_password,
)
from .db import SessionLocal, get_db, run_migrations
from .game import Game, GameError, normalize_settings, other_side, settings_error
from .models import User
from .replays import get_replay, list_replays, save_replay
from .version import SERVER_VERSION, version_text, versions_compatible

app = FastAPI(title="Sex3 Poker Dvor Server")


class AuthCredentials(BaseModel):
    username: str
    password: str


@app.on_event("startup")
def _startup() -> None:
    run_migrations()


def _auth_user(db: Session, authorization: str | None) -> User | None:
    if not authorization:
        return None
    token = authorization.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return get_user_by_token(db, token)


@app.post("/auth/register")
def auth_register(payload: AuthCredentials, db: Session = Depends(get_db)) -> dict:
    username = payload.username.strip()
    error = username_error(username)
    if error:
        raise HTTPException(status_code=400, detail=error)
    if not payload.password:
        raise HTTPException(status_code=400, detail="Пароль не может быть пустым.")
    if len(payload.password) > 128:
        raise HTTPException(status_code=400, detail="Пароль слишком длинный.")
    if get_user_by_username(db, username) is not None:
        raise HTTPException(status_code=409, detail="Этот никнейм уже занят.")
    try:
        user = create_user(db, username, payload.password)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Этот никнейм уже занят.")
    token = issue_token(db, user)
    return {
        "token": token,
        "user": {"id": user.id, "username": user.username, "rating": user.rating},
        "server_version": SERVER_VERSION,
    }


@app.post("/auth/login")
def auth_login(payload: AuthCredentials, db: Session = Depends(get_db)) -> dict:
    username = payload.username.strip()
    user = get_user_by_username(db, username)
    if user is None or not verify_password(user, payload.password):
        raise HTTPException(status_code=401, detail="Неверный никнейм или пароль.")
    token = issue_token(db, user)
    return {
        "token": token,
        "user": {"id": user.id, "username": user.username, "rating": user.rating},
        "server_version": SERVER_VERSION,
    }


@app.get("/auth/me")
def auth_me(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    user = _auth_user(db, authorization)
    if user is None:
        raise HTTPException(status_code=401, detail="Сессия не найдена.")
    return {
        "user": {"id": user.id, "username": user.username, "rating": user.rating},
        "server_version": SERVER_VERSION,
    }


@app.post("/auth/logout")
def auth_logout(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    if authorization:
        token = authorization.strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        revoke_token(db, token)
    return {"ok": True}


@dataclass
class ClientSession:
    websocket: WebSocket
    side: str | None = None
    game_id: str | None = None
    nickname: str = "Игрок"
    user_id: str | None = None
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
    ratings_applied: bool = False
    timer_task: asyncio.Task | None = None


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
        "version": SERVER_VERSION,
        "creators": len(waiting_creators),
        "finders": len(waiting_finders),
        "queue": len(waiting_creators) + len(waiting_finders),
        "games": len(games),
    }


@app.get("/leaderboard")
def leaderboard(db: Session = Depends(get_db)) -> dict:
    users = db.scalars(
        select(User).order_by(User.rating.desc(), User.username.asc())
    ).all()
    return {
        "server_version": SERVER_VERSION,
        "players": [
            {
                "username": user.username,
                "rating": int(user.rating or 1200),
            }
            for user in users
        ],
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    token = websocket.query_params.get("token", "")
    client_version = websocket.query_params.get("version", "").strip()
    with SessionLocal() as db:
        user = get_user_by_token(db, token)
        username = user.username if user is not None else ""
        user_id = user.id if user is not None else ""
    if not user_id:
        await websocket.close(code=4401)
        return

    await websocket.accept()
    if not versions_compatible(SERVER_VERSION, client_version):
        message = version_text(SERVER_VERSION, client_version)
        await websocket.send_json(
            {
                "type": "version_mismatch",
                "server_version": SERVER_VERSION,
                "client_version": client_version,
                "message": message,
            }
        )
        await websocket.close(code=4402)
        return

    session = ClientSession(
        websocket=websocket,
        nickname=username,
        user_id=user_id,
    )
    sessions[id(websocket)] = session
    await _send(session, {"type": "hello", "server_version": SERVER_VERSION})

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
    if nickname is not None and not session.user_id:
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
    if nickname is not None and not session.user_id:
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
        await _send(session, {"type": "resigned", "rating": room.game.ratings.get(session.side)})


async def _handle_action_locked(session: ClientSession, message: dict) -> None:
    if session.game_id is None or session.side is None:
        await _send(session, {"type": "error", "message": "Вы не в матче."})
        return

    room = games.get(session.game_id)
    if room is None:
        await _send(session, {"type": "error", "message": "Матч не найден."})
        return

    if room.game.sync_clock():
        loser = room.game.current_player
        _record_room_action(
            room,
            loser,
            "timeout",
            {"type": "action", "action": "timeout"},
        )
        payloads = {
            side: room.game.state_for(side)
            for side in room.sessions
        }
        for side, player in list(room.sessions.items()):
            await _send(player, {"type": "state", "state": payloads[side]})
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
    ratings = {"white": 1200, "black": 1200}
    with SessionLocal() as db:
        for side, player in {creator.side: creator, finder.side: finder}.items():
            if not player.user_id:
                continue
            user = db.get(User, player.user_id)
            if user is not None:
                ratings[side] = int(user.rating or 1200)
    room = GameRoom(
        room_id=room_id,
        game=Game(settings=settings, nicknames=nicknames, ratings=ratings),
        sessions={creator.side: creator, finder.side: finder},
        started_at=datetime.now(),
    )
    room.initial_state = room.game.state_for("white")
    creator.game_id = room_id
    finder.game_id = room_id
    games[room_id] = room
    room.timer_task = asyncio.create_task(_room_timer_loop(room))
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
        _apply_room_ratings(room)
        room.events[-1]["state"] = room.game.state_for("white")
        _persist_replay(room)


def _apply_room_ratings(room: GameRoom) -> None:
    if room.ratings_applied or room.game.result is None:
        return
    room.ratings_applied = True
    winner = str(room.game.result.get("winner", ""))
    if winner not in ("white", "black", "draw"):
        return

    white_session = room.sessions.get("white")
    black_session = room.sessions.get("black")
    if white_session is None or black_session is None:
        return
    if not white_session.user_id or not black_session.user_id:
        return
    if white_session.user_id == black_session.user_id:
        return

    with SessionLocal() as db:
        white_user = db.get(User, white_session.user_id)
        black_user = db.get(User, black_session.user_id)
        if white_user is None or black_user is None:
            return
        white_rating = int(white_user.rating or 1200)
        black_rating = int(black_user.rating or 1200)

        if winner == "draw":
            white_score = black_score = 0.5
        elif winner == "white":
            white_score, black_score = 1.0, 0.0
        else:
            white_score, black_score = 0.0, 1.0

        new_white = max(100, white_rating + elo_delta(white_rating, black_rating, white_score))
        new_black = max(100, black_rating + elo_delta(black_rating, white_rating, black_score))
        white_user.rating = new_white
        black_user.rating = new_black
        db.commit()
        room.game.ratings["white"] = new_white
        room.game.ratings["black"] = new_black
        room.game.rating_changes = {
            "white": new_white - white_rating,
            "black": new_black - black_rating,
        }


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


async def _room_timer_loop(room: GameRoom) -> None:
    try:
        while True:
            await asyncio.sleep(0.5)
            timed_out = False
            payloads: dict[str, dict] = {}
            clock_payload: dict = {}
            async with turn_lock:
                if games.get(room.room_id) is not room:
                    return
                if room.game.game_over:
                    return
                timed_out = room.game.sync_clock()
                if timed_out:
                    loser = room.game.current_player
                    _record_room_action(
                        room,
                        loser,
                        "timeout",
                        {"type": "action", "action": "timeout"},
                    )
                    payloads = {
                        side: room.game.state_for(side)
                        for side in room.sessions
                    }
                else:
                    clock_payload = room.game.clock_payload()

            if timed_out:
                for side, player in list(room.sessions.items()):
                    await _send(player, {"type": "state", "state": payloads[side]})
                return

            for player in list(room.sessions.values()):
                await _send(player, {"type": "clock", "clock": clock_payload})
    except asyncio.CancelledError:
        return
    except Exception:
        return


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
