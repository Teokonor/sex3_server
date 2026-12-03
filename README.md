# Sex3 Poker Dvor Server

Сервер игры на FastAPI + WebSocket. Один uvicorn-воркер, состояние матчей хранится в памяти.

## Быстрый деплой на хостинг через Docker

На хостинге нужен только Docker с Compose. Сервер публикует **только порт 3322**,
поэтому существующий сайт на 80/443 не затрагивается.

Скопируйте на хостинг папку `sex3_server` целиком — локальная папка `venv` для Docker не нужна
(она исключена через `.dockerignore`).

```bash
cd /path/to/sex3_server
docker compose up -d --build
```

Если команда `docker compose` недоступна, обновите Docker Compose до актуальной версии.

Проверка:

```bash
docker compose ps
docker compose logs -f --tail=100
curl http://SERVER_IP:3322/health
```

Ожидаемый ответ:

```json
{"status":"ok","queue":0,"games":0}
```

WebSocket для клиентов:

```text
ws://SERVER_IP:3322/ws
```

### Обновление

```bash
cd /path/to/sex3_server
docker compose up -d --build
```

### Остановка

```bash
docker compose down
```

### Firewall

На хостинге нужно разрешить входящие TCP-соединения на порт `3322`.
Если используется `ufw`:

```bash
sudo ufw allow 3322/tcp
```

Также порт нужно разрешить в панели хостинга/облака, если там есть отдельный firewall.

### Если порт 3322 уже занят

Измените порт в `docker-compose.yml`:

```yaml
ports:
  - "ДРУГОЙ_ПОРТ:3322"
```

и передайте клиентам новый адрес. Внутри контейнера сервер всё равно слушает `3322`.

### Важно

- Контейнер работает с `restart: unless-stopped` и сам перезапускается после сбоя/ребута.
- Состояние матчей хранится в памяти контейнера. При перезапуске активные матчи теряются,
  клиенты просто ищут новый матч.
- Никакие другие порты, кроме `3322`, не публикуются.
- TLS/WSS не настроен: используется обычный `ws://` по IP. Для `wss://` нужен отдельный
  reverse proxy, но он занял бы 443 и мог бы конфликтовать с другим сайтом.

## Клиент

В клиенте адрес сервера по умолчанию — `ws://176.53.245.145:3322/ws`.
Для другого IP запускайте клиент с адресом:

```text
godot --path sex3_client -- --server=ws://WHITE_IP:3322/ws
```

Либо измените `DEFAULT_SERVER_URL` в `sex3_client/scripts/main.gd`.

## Локальный запуск без Docker

```powershell
cd C:\Lembo\Sex3\sex3_server
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe run.py
```

Или с активированным venv:

```powershell
python run.py
```

## Протокол

Клиент подключается к `/ws`, затем отправляет `find_match`. Когда набирается два игрока,
сервер создаёт матч, случайно распределяет белых/чёрных и присылает каждому своё состояние.

Команды клиента:

```json
{"type": "find_match"}
{"type": "cancel_search"}
{"type": "resign"}
{"type": "action", "action": "move", "piece": "white_king", "to": [2, 3]}
{"type": "action", "action": "special", "slot": 2}
{"type": "action", "action": "rotate", "step": -1}
{"type": "action", "action": "collect"}
{"type": "action", "action": "skip"}
```

Сообщения сервера:

- `hello` — соединение установлено;
- `searching` — игрок в очереди;
- `match_found` — матч найден, внутри `state` состояние для этого игрока;
- `state` — обновление состояния после хода;
- `error` — некорректная команда/ход;
- `opponent_left` — соперник отключился;
- `resigned` — подтверждение выхода из матча.

Руки сейчас открыты: в состоянии приходят своя рука (`hand`) и рука соперника
(`opponent_hand`). Это управляется флагом `HANDS_PUBLIC` в `app/game.py`.

Итоговые комбинации открываются независимо от этого флага: в `result` приходят
названия и карты комбинаций обоих игроков. Логика `_result_payload()` отделена от
логики видимости рук.

При выходе из игры (`resign`) сопернику засчитывается победа, а в состоянии
остаётся `result.reason = "opponent_left"`.

В колоде есть 8 карт ликвидации `m_1` и 8 карт защиты `m_s`. Они не раздаются на руку,
но могут быть на поле и появляются при уходе фигуры с пустой клетки. Для применения карты
фигура должна стоять на ней; клиент отправляет `action: special` с индексом общей ячейки
слева. Защищённые общие карты передаются в `state.community_auras`.

Стартовые клетки фигур пустые (`m_0` на клиенте). При уходе фигуры с пустой клетки сервер
достаёт из оставшейся колоды новую случайную карту.

## Проверка

```powershell
python -m compileall app
```

## Файлы Docker

```text
Dockerfile
docker-compose.yml
.dockerignore
```
