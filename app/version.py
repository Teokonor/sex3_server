from __future__ import annotations


# Формат версии: 0.x
# Первое число не меняется до релиза.
# Второе число меняется при изменениях серверной части.
SERVER_VERSION = "0.5"
SERVER_MAJOR = 0
SERVER_MINOR = 5


def parse_version(value: str) -> tuple[int, int, int] | None:
    parts = str(value).strip().removeprefix("v").split(".")
    if not parts or not parts[0].isdigit():
        return None
    major = int(parts[0])
    minor = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    patch = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    return major, minor, patch


def versions_compatible(server_version: str, client_version: str) -> bool:
    server = parse_version(server_version)
    client = parse_version(client_version)
    if server is None or client is None:
        return False
    return server[0] == client[0] and server[1] == client[1]


def version_text(server_version: str, client_version: str) -> str:
    shown_client = str(client_version).strip() or "неизвестна"
    return (
        f"Версия сервера {server_version}, версия клиента {shown_client}, "
        "невозможно подключиться."
    )
