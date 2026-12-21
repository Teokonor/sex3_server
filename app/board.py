from __future__ import annotations

Cell = tuple[int, int]
Wall = tuple[str, int, int]

ADJACENT_OFFSETS = [
    (-1, -1), (0, -1), (1, -1),
    (-1, 0), (1, 0),
    (-1, 1), (0, 1), (1, 1),
]
KNIGHT_OFFSETS = [
    (1, -2), (2, -1), (2, 1), (1, 2),
    (-1, 2), (-2, 1), (-2, -1), (-1, -2),
]
ROOK_DIRECTIONS = [(1, 0), (-1, 0), (0, 1), (0, -1)]
BISHOP_DIRECTIONS = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
QUEEN_DIRECTIONS = ROOK_DIRECTIONS + BISHOP_DIRECTIONS

CASTLE_DIRECTION_ORDER = ["ne", "se", "sw", "nw"]
CASTLE_DIRECTION_CELLS = {
    "ne": (1, -1),
    "se": (1, 1),
    "sw": (-1, 1),
    "nw": (-1, -1),
}
WALL_ORIENTATIONS = ("vertical", "horizontal")


def wall_blocks_step(walls: set[Wall], start: Cell, end: Cell) -> bool:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    if dx and dy:
        vx = max(start[0], end[0])
        vy = max(start[1], end[1])
        north = ("h", vx - 1, vy) in walls
        south = ("h", vx, vy) in walls
        west = ("v", vx, vy - 1) in walls
        east = ("v", vx, vy) in walls
        if dx * dy > 0:
            return (north or east) and (south or west)
        return (north or west) and (south or east)
    if dx:
        key = ("v", max(start[0], end[0]), start[1])
    else:
        key = ("h", start[0], max(start[1], end[1]))
    return key in walls


def wall_path_clear(walls: set[Wall], origin: Cell, target: Cell) -> bool:
    dx = 0 if target[0] == origin[0] else (1 if target[0] > origin[0] else -1)
    dy = 0 if target[1] == origin[1] else (1 if target[1] > origin[1] else -1)
    cx, cy = origin
    while (cx, cy) != target:
        nx, ny = cx + dx, cy + dy
        if wall_blocks_step(walls, (cx, cy), (nx, ny)):
            return False
        cx, cy = nx, ny
    return True


def wall_segments(point: Cell, orientation: str, board_size: int) -> list[Wall]:
    gx, gy = point
    if orientation == "vertical":
        return [("v", gx, gy - 1), ("v", gx, gy)]
    return [("h", gx - 1, gy), ("h", gx, gy)]


def hanged_man_wall_segments(point: Cell, board_size: int) -> list[Wall]:
    """Стенки вокруг области 2×2 с центром в точке между клетками.

    Точка должна быть строго внутри поля: 1 <= gx, gy <= board_size - 1.
    Стороны, совпадающие с границей поля, не добавляются.
    """
    gx, gy = point
    if not (1 <= gx <= board_size - 1 and 1 <= gy <= board_size - 1):
        return []
    segments: list[Wall] = []
    if gy - 1 >= 1:
        segments.extend([("h", gx - 1, gy - 1), ("h", gx, gy - 1)])
    if gy + 1 <= board_size - 1:
        segments.extend([("h", gx - 1, gy + 1), ("h", gx, gy + 1)])
    if gx - 1 >= 1:
        segments.extend([("v", gx - 1, gy - 1), ("v", gx - 1, gy)])
    if gx + 1 <= board_size - 1:
        segments.extend([("v", gx + 1, gy - 1), ("v", gx + 1, gy)])
    return segments


def cannon_protected_cells(
    castle_cell: Cell,
    direction_key: str,
    cannon_range: int,
    walls: set[Wall],
    board_size: int,
) -> set[Cell]:
    direction = CASTLE_DIRECTION_CELLS.get(
        direction_key, CASTLE_DIRECTION_CELLS["nw"]
    )
    cells: set[Cell] = set()
    if cannon_range == 3:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                target = (castle_cell[0] + dx, castle_cell[1] + dy)
                if 0 <= target[0] < board_size and 0 <= target[1] < board_size:
                    cells.add(target)
    else:
        for dx in range(cannon_range):
            for dy in range(cannon_range):
                if dx == 0 and dy == 0:
                    continue
                target = (
                    castle_cell[0] + direction[0] * dx,
                    castle_cell[1] + direction[1] * dy,
                )
                if 0 <= target[0] < board_size and 0 <= target[1] < board_size:
                    cells.add(target)

    return {cell for cell in cells if wall_path_clear(walls, castle_cell, cell)}
