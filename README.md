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

В клиенте адрес сервера по умолчанию — `ws://192.168.2.4:3322/ws`.
Для хостинга запускайте клиент с адресом белого IP:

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
{"type": "action", "action": "move", "piece": "white_king", "to": [2, 3]}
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
- `opponent_left` — соперник покинул матч.

Состояние в `state` содержит только руку текущего игрока. Рука соперника в клиент
не передаётся вообще. На вскрытии сопернику отправляется только название его комбинации,
без карт.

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
