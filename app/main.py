from __future__ import annotations

import asyncio
import json
import random
from dataclasses import dataclass, field
from datetime import datetime
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import elo_delta, get_user_by_token
from .auth_routes import auth_user, router as auth_router
from .db import SessionLocal, get_db, run_migrations
from .game import Game, GameError, other_side
from .settings import normalize_settings, settings_error
from .models import User
from .replays import collect_replay_stats, get_replay, list_replays, save_replay
from .version import SERVER_VERSION, version_text, versions_compatible

app = FastAPI(title="Sex3 Poker Dvor Server")
app.include_router(auth_router)


@app.on_event("startup")
def _startup() -> None:
    run_migrations()


@dataclass
class ClientSession:
    websocket: WebSocket
    side: str | None = None
    game_id: str | None = None
    nickname: str = "Игрок"
    user_id: str | None = None
    queued: bool = False
    queue_role: str | None = None
    private_code: str | None = None
    settings: dict = field(default_factory=dict)
    connected: bool = True


@dataclass
class PrivateRoom:
    code: str
    creator: ClientSession
    settings: dict
    created_at: datetime = field(default_factory=datetime.now)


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
    private_code: str | None = None


sessions: dict[int, ClientSession] = {}
waiting_creators: list[ClientSession] = []
waiting_finders: list[ClientSession] = []
waiting_private: dict[str, PrivateRoom] = {}
private_games: dict[str, str] = {}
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


def _leaderboard_payload(db: Session) -> dict:
    users = db.scalars(
        select(User).order_by(User.rating.desc(), User.username.asc())
    ).all()
    return {
        "server_version": SERVER_VERSION,
        "players": [
            {
                "username": user.username,
                "rating": int(user.rating or 1200),
                "wins": int(user.wins or 0),
                "draws": int(user.draws or 0),
                "losses": int(user.losses or 0),
                "winrate": (
                    round(
                        int(user.wins or 0)
                        * 100.0
                        / max(
                            1,
                            int(user.wins or 0)
                            + int(user.draws or 0)
                            + int(user.losses or 0),
                        ),
                        1,
                    )
                ),
            }
            for user in users
        ],
    }


@app.get("/leaderboard")
def leaderboard(db: Session = Depends(get_db)) -> dict:
    return _leaderboard_payload(db)


@app.post("/leaderboard/recalculate")
def leaderboard_recalculate(db: Session = Depends(get_db)) -> dict:
    """Пересчитывает W/D/L по всем файлам повторов, не меняя Elo."""
    stats, scanned = collect_replay_stats()
    users = db.scalars(select(User)).all()
    updated = 0
    for user in users:
        entry = stats.get(
            user.username, {"wins": 0, "draws": 0, "losses": 0}
        )
        wins = int(entry["wins"])
        draws = int(entry["draws"])
        losses = int(entry["losses"])
        if (
            int(user.wins or 0),
            int(user.draws or 0),
            int(user.losses or 0),
        ) != (wins, draws, losses):
            user.wins = wins
            user.draws = draws
            user.losses = losses
            updated += 1
    db.commit()
    payload = _leaderboard_payload(db)
    payload["updated"] = updated
    payload["replays"] = scanned
    return payload


@app.get("/auth/active_match")
def auth_active_match(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    user = auth_user(db, authorization)
    if user is None:
        raise HTTPException(status_code=401, detail="Требуется авторизация.")
    found = _find_active_room_for_user(user.id)
    if found is None:
        return {
            "active": False,
            "server_version": SERVER_VERSION,
            "username": user.username,
            "state": None,
        }
    room, session = found
    return {
        "active": True,
        "server_version": SERVER_VERSION,
        "username": user.username,
        "state": room.game.state_for(session.side or "white"),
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

    old_websocket: WebSocket | None = None
    was_connected = False
    rebound = False
    async with state_lock:
        existing = _find_user_session_locked(user_id)
        if existing is not None:
            # Игрок вернулся в активный (или завершённый, но ещё не покинутый)
            # матч: перепривязываем его сохранённую сессию к новому сокету.
            session = existing
            old_websocket = session.websocket
            was_connected = session.connected
            if old_websocket is not None and old_websocket is not websocket:
                sessions.pop(id(old_websocket), None)
            session.websocket = websocket
            session.connected = True
            session.nickname = username
            sessions[id(websocket)] = session
            rebound = True
        else:
            session = ClientSession(
                websocket=websocket,
                nickname=username,
                user_id=user_id,
            )
            sessions[id(websocket)] = session
    if (
        rebound
        and was_connected
        and old_websocket is not None
        and old_websocket is not websocket
    ):
        try:
            await old_websocket.close(code=4000)
        except Exception:
            pass
    await _send(session, {"type": "hello", "server_version": SERVER_VERSION})
    if rebound:
        room = games.get(session.game_id or "")
        if room is not None and session.side in room.sessions:
            await _send(
                session,
                {
                    "type": "reconnected",
                    "state": room.game.state_for(session.side or "white"),
                },
            )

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
            elif message_type == "create_private_match":
                await _handle_create_private_match(
                    session,
                    message.get("settings"),
                    message.get("nickname"),
                )
            elif message_type == "find_match":
                await _handle_find_match(session, message.get("nickname"))
            elif message_type == "join_private":
                await _handle_join_private(
                    session,
                    message.get("code"),
                    message.get("nickname"),
                )
            elif message_type == "cancel_search":
                await _handle_cancel_search(session)
            elif message_type == "resume_match":
                await _handle_resume_match(session)
            elif message_type == "leave_match":
                await _handle_leave_match(session)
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
        await _handle_disconnect(session, websocket)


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

    match_pairs: list[tuple[ClientSession, str]] = []
    room_for_match: GameRoom | None = None
    should_wait = False
    error_message = ""

    async with state_lock:
        if session.game_id is not None and not _leave_finished_game_locked(session):
            error_message = "Активный матч можно завершить только кнопкой «Сдаться»."
        if not error_message:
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

    if error_message:
        await _send(session, {"type": "error", "message": error_message})
        return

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


async def _handle_create_private_match(
    session: ClientSession,
    raw_settings: object,
    nickname: object = None,
) -> None:
    """Создатель получает шестизначный код и ждёт игрока с этим кодом."""
    if nickname is not None and not session.user_id:
        session.nickname = str(nickname)
    normalized = normalize_settings(raw_settings)
    error = settings_error(normalized)
    if error:
        await _send(session, {"type": "error", "message": error})
        return

    code = ""
    error_message = ""
    async with state_lock:
        if session.game_id is not None and not _leave_finished_game_locked(session):
            error_message = "Активный матч можно завершить только кнопкой «Сдаться»."
        if not error_message:
            _remove_from_queues_locked(session)
            session.settings = normalized
            code = _generate_private_code_locked()
            waiting_private[code] = PrivateRoom(
                code=code,
                creator=session,
                settings=normalized,
            )
            session.private_code = code
            session.queued = True
            session.queue_role = "private"

    if error_message:
        await _send(session, {"type": "error", "message": error_message})
        return

    await _send(session, {"type": "private_room_created", "code": code})


async def _handle_find_match(session: ClientSession, nickname: object = None) -> None:
    """Игрок ищет уже созданный и ожидающий матч."""
    if nickname is not None and not session.user_id:
        session.nickname = str(nickname)
    match_pairs: list[tuple[ClientSession, str]] = []
    room_for_match: GameRoom | None = None
    should_wait = False
    error_message = ""

    async with state_lock:
        if session.game_id is not None and not _leave_finished_game_locked(session):
            error_message = "Активный матч можно завершить только кнопкой «Сдаться»."
        if not error_message:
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

    if error_message:
        await _send(session, {"type": "error", "message": error_message})
        return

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


async def _handle_join_private(
    session: ClientSession,
    raw_code: object,
    nickname: object = None,
) -> None:
    """Подключает игрока к ожидающей закрытой комнате по коду."""
    if nickname is not None and not session.user_id:
        session.nickname = str(nickname)
    code = str(raw_code).strip() if raw_code is not None else ""
    if len(code) != 6 or not code.isdigit():
        code = ""

    match_pairs: list[tuple[ClientSession, str]] = []
    room_for_match: GameRoom | None = None
    error_message = ""

    async with state_lock:
        if session.game_id is not None and not _leave_finished_game_locked(session):
            error_message = "Активный матч можно завершить только кнопкой «Сдаться»."
        if not error_message:
            _remove_from_queues_locked(session)

            private = waiting_private.get(code) if code else None
            if private is not None:
                if private.creator is session:
                    error_message = "Нельзя подключиться к собственной комнате."
                else:
                    waiting_private.pop(code, None)
                    creator = private.creator
                    creator.private_code = None
                    _remove_from_queues_locked(creator)
                    room_for_match = _create_match_locked(
                        creator,
                        session,
                        private.settings,
                        private_code=code,
                    )
                    match_pairs = [
                        (creator, creator.side or "white"),
                        (session, session.side or "black"),
                    ]
            elif code and code in private_games:
                room = games.get(private_games.get(code, ""))
                if room is not None and not room.game.game_over:
                    error_message = "в этой комнате уже идёт игра"
                else:
                    private_games.pop(code, None)
                    error_message = "комнаты с таким номером не существует"
            else:
                error_message = "комнаты с таким номером не существует"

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

    if error_message:
        await _send(session, {"type": "error", "message": error_message})


async def _handle_cancel_search(session: ClientSession) -> None:
    error_message = ""
    async with state_lock:
        if session.game_id is not None and not _leave_finished_game_locked(session):
            error_message = "Активный матч можно завершить только кнопкой «Сдаться»."
        else:
            _remove_from_queues_locked(session)
    if error_message:
        await _send(session, {"type": "error", "message": error_message})


async def _handle_resume_match(session: ClientSession) -> None:
    async with state_lock:
        room = games.get(session.game_id or "")
        valid = (
            room is not None
            and session.side is not None
            and room.sessions.get(session.side) is session
        )
        state = room.game.state_for(session.side or "white") if valid else None
    if state is None:
        await _send(session, {"type": "error", "message": "Активный матч не найден."})
        return
    await _send(session, {"type": "reconnected", "state": state})


async def _handle_leave_match(session: ClientSession) -> None:
    async with state_lock:
        if session.game_id is not None and not _leave_finished_game_locked(session):
            error_message = "Активный матч можно завершить только кнопкой «Сдаться»."
        else:
            error_message = ""
    if error_message:
        await _send(session, {"type": "error", "message": error_message})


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

        side = session.side
        try:
            room.game.resign(side)
        except GameError as error:
            await _send(session, {"type": "error", "message": str(error)})
            return

        _record_room_action(room, side, "resign", {"type": "action", "action": "resign"})
        rating = room.game.ratings.get(side)

        opponent_side = other_side(side)
        opponent_session = room.sessions.get(opponent_side)
        opponent_state = (
            room.game.state_for(opponent_side)
            if opponent_session is not None
            else None
        )

        # Сдавшийся игрок покидает матч. Соперник остаётся привязан к комнате
        # (в том числе если он сейчас без соединения), чтобы после переподключения
        # сразу получить финальный экран с результатом.
        _release_private_code_locked(room)
        room.sessions.pop(side, None)
        session.game_id = None
        session.side = None
        if not room.sessions:
            games.pop(room.room_id, None)

        if opponent_session is not None and opponent_state is not None:
            await _send(
                opponent_session,
                {"type": "state", "state": opponent_state},
            )
        await _send(session, {"type": "resigned", "rating": rating})


async def _handle_action_locked(session: ClientSession, message: dict) -> None:
    if session.game_id is None or session.side is None:
        await _send(session, {"type": "error", "message": "Вы не в матче."})
        return

    room = games.get(session.game_id)
    if room is None:
        await _send(session, {"type": "error", "message": "Матч не найден."})
        return

    if room.game.phase == "draw":
        if room.game._sync_draw_timer():
            _finalize_draw_timeout_locked(room)
            payloads = {
                side: room.game.state_for(side)
                for side in room.sessions
            }
            for side, player in list(room.sessions.items()):
                await _send(player, {"type": "state", "state": payloads[side]})
            return
    elif room.game.sync_clock():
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
        if action == "draw_toggle":
            index = int(message.get("index", -1))
            room.game.draw_toggle(session.side, index)
        elif action == "draw_confirm":
            room.game.draw_confirm(session.side)
        elif action == "move":
            piece = str(message.get("piece", ""))
            target_raw = message.get("to")
            if not isinstance(target_raw, list) or len(target_raw) != 2:
                raise GameError("Некорректная целевая клетка.")
            target = (int(target_raw[0]), int(target_raw[1]))
            room.game.move(session.side, piece, target)
        elif action == "special":
            room.game.use_special(session.side, message)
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


async def _handle_disconnect(session: ClientSession, websocket: WebSocket) -> None:
    if session.websocket is not websocket:
        # Сессия уже перепривязана к новому сокету — старый disconnect игнорируем.
        sessions.pop(id(websocket), None)
        return
    sessions.pop(id(websocket), None)
    async with state_lock:
        _remove_from_queues_locked(session)
        if session.game_id is not None:
            room = games.get(session.game_id)
            if room is not None and session.side in room.sessions:
                # Потеря связи не завершает матч и не уведомляет соперника:
                # сессия остаётся в комнате, таймер продолжает идти.
                session.connected = False
                return
            session.game_id = None
            session.side = None


def _create_match_locked(
    creator: ClientSession,
    finder: ClientSession,
    settings: dict,
    private_code: str | None = None,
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
        private_code=private_code,
    )
    room.initial_state = room.game.state_for("white", replay=True)
    creator.game_id = room_id
    finder.game_id = room_id
    games[room_id] = room
    if private_code:
        private_games[private_code] = room_id
    room.timer_task = asyncio.create_task(_room_timer_loop(room))
    return room


def _generate_private_code_locked() -> str:
    for _ in range(1000):
        code = f"{random.randrange(1_000_000):06d}"
        if code not in waiting_private and code not in private_games:
            return code
    raise RuntimeError("Не удалось сгенерировать код комнаты.")


def _remove_from_queues_locked(session: ClientSession) -> None:
    for queue in (waiting_creators, waiting_finders):
        try:
            queue.remove(session)
        except ValueError:
            pass
    if session.private_code:
        private = waiting_private.get(session.private_code)
        if private is not None and private.creator is session:
            waiting_private.pop(session.private_code, None)
        session.private_code = None
    session.queued = False
    session.queue_role = None


def _release_private_code_locked(room: GameRoom) -> None:
    if room.private_code and private_games.get(room.private_code) == room.room_id:
        private_games.pop(room.private_code, None)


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
        "state": room.game.state_for("white", replay=True),
    })
    if room.game.game_over:
        _apply_room_ratings(room)
        room.events[-1]["state"] = room.game.state_for("white", replay=True)
        _persist_replay(room)
        _release_private_code_locked(room)


def _finalize_draw_timeout_locked(room: GameRoom) -> bool:
    if room.game.game_over or room.game.phase != "draw":
        return False
    room.game._finalize_draw_selection()
    _record_room_action(
        room,
        "",
        "draw_timeout",
        {"type": "action", "action": "draw_timeout"},
    )
    return True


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
        if winner == "draw":
            white_user.draws = int(white_user.draws or 0) + 1
            black_user.draws = int(black_user.draws or 0) + 1
        elif winner == "white":
            white_user.wins = int(white_user.wins or 0) + 1
            black_user.losses = int(black_user.losses or 0) + 1
        else:
            white_user.losses = int(white_user.losses or 0) + 1
            black_user.wins = int(black_user.wins or 0) + 1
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
            draw_finished = False
            payloads: dict[str, dict] = {}
            clock_payload: dict = {}
            async with turn_lock:
                if games.get(room.room_id) is not room:
                    return
                if room.game.game_over:
                    return
                if room.game.phase == "draw":
                    if room.game._sync_draw_timer():
                        draw_finished = _finalize_draw_timeout_locked(room)
                        payloads = {
                            side: room.game.state_for(side)
                            for side in room.sessions
                        }
                    else:
                        clock_payload = room.game.clock_payload()
                else:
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

            if draw_finished:
                for side, player in list(room.sessions.items()):
                    await _send(player, {"type": "state", "state": payloads[side]})
                continue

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


def _leave_finished_game_locked(session: ClientSession) -> bool:
    """Отсоединяет игрока от завершённого матча.

    Возвращает False, если игрок ещё в активном матче: выйти из него можно
    только кнопкой «Сдаться».
    """
    if session.game_id is None:
        return True
    room = games.get(session.game_id)
    if room is None:
        session.game_id = None
        session.side = None
        return True
    if not room.game.game_over:
        return False
    side = session.side
    if side is not None:
        room.sessions.pop(side, None)
    session.game_id = None
    session.side = None
    if not room.sessions:
        games.pop(room.room_id, None)
    return True


def _find_user_session_locked(user_id: str) -> ClientSession | None:
    if not user_id:
        return None
    for room in games.values():
        for player in room.sessions.values():
            if player.user_id == user_id:
                return player
    return None


def _find_active_room_for_user(user_id: str) -> tuple[GameRoom, ClientSession] | None:
    session = _find_user_session_locked(user_id)
    if session is None or session.game_id is None:
        return None
    room = games.get(session.game_id)
    if room is None or session.side not in room.sessions:
        return None
    return room, session


async def _send(session: ClientSession, payload: dict) -> None:
    try:
        await session.websocket.send_json(payload)
    except Exception:
        # Окончательно чистим такого клиента при следующем disconnect.
        pass
