"""Breadth-first path finding for the RMFS warehouse grid.

This module calculates routes only. It does not move robots, update orders,
run reinforcement learning, or render the warehouse.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import TypeAlias

from models.shelf import Shelf
from models.warehouse import Warehouse


Position: TypeAlias = tuple[int, int]


@dataclass(frozen=True, slots=True)
class PathResult:
    """Represent the result of a path-finding request.

    Args:
        found: Whether a valid path was found.
        path: Ordered positions from the start to the goal.
        distance: Number of movements in the path, or ``None`` if no path
            exists.
    """

    found: bool
    path: tuple[Position, ...]
    distance: int | None


class PathFinder:
    """Find shortest paths through a warehouse using BFS.

    Shelf cells are blocked unless the shelf cell is the requested goal. This
    allows a robot to reach its target shelf while preventing it from moving
    through other shelves.

    Args:
        warehouse: Warehouse whose dimensions and shelf positions define the
            navigation grid.
    """

    _DIRECTIONS: tuple[Position, ...] = (
        (-1, 0),  # up
        (1, 0),  # down
        (0, -1),  # left
        (0, 1),  # right
    )

    def __init__(self, warehouse: Warehouse) -> None:
        """Initialize a path finder for the given warehouse."""

        self.warehouse = warehouse
        self._shelf_positions: frozenset[Position] = frozenset()
        self._carried_shelf_objects: set[int] = set()
        self._path_cache: dict[tuple[Position, Position], PathResult] = {}
        self.invalidate()

    def invalidate(self) -> None:
        """Rebuild walkability from current shelf positions.

        Shelves that are currently carried by a robot are excluded from the
        obstacle set because their original cell is empty. Cached routes are
        cleared because the grid may have changed.
        """

        self._shelf_positions = frozenset(
            shelf.position
            for shelf in self.warehouse.shelves
            if id(shelf) not in self._carried_shelf_objects
        )
        self._path_cache.clear()

    def set_shelf_carried(self, shelf: Shelf, carried: bool) -> None:
        """Mark a shelf as carried or placed and refresh walkability."""

        shelf_key = id(shelf)
        if carried:
            self._carried_shelf_objects.add(shelf_key)
        else:
            self._carried_shelf_objects.discard(shelf_key)
        self.invalidate()

    def find_path(
        self,
        start: Position,
        goal: Position,
        blocked_cells: frozenset[Position] = frozenset(),
    ) -> PathResult:
        """Find the shortest walkable path from ``start`` to ``goal``.

        The returned path includes both the start and goal positions. If the
        goal cannot be reached, the result contains an empty path and a
        distance of ``None``. ``blocked_cells`` adds temporary obstacles,
        which is used to reroute around a robot that blocks a corridor.
        """

        self._validate_position(start, "start")
        self._validate_position(goal, "goal")

        cache_key = (start, goal)
        cached_result = self._path_cache.get(cache_key)
        if not blocked_cells and cached_result is not None:
            return cached_result

        if start == goal:
            result = PathResult(found=True, path=(start,), distance=0)
            if not blocked_cells:
                self._path_cache[cache_key] = result
            return result

        queue: deque[Position] = deque([start])
        visited: set[Position] = {start}
        parents: dict[Position, Position | None] = {start: None}

        while queue:
            current = queue.popleft()

            for neighbor in self.get_neighbors(current, goal):
                if neighbor in visited or neighbor in blocked_cells:
                    continue

                visited.add(neighbor)
                parents[neighbor] = current

                if neighbor == goal:
                    path = self._reconstruct_path(parents, goal)
                    result = PathResult(
                        found=True,
                        path=path,
                        distance=len(path) - 1,
                    )
                    if not blocked_cells:
                        self._path_cache[cache_key] = result
                    return result
                queue.append(neighbor)

        result = PathResult(found=False, path=(), distance=None)
        if not blocked_cells:
            self._path_cache[cache_key] = result
        return result

    def find_distances(
        self,
        start: Position,
        goals: set[Position],
    ) -> dict[Position, int]:
        """Return shortest distances from ``start`` to reachable goals.

        Shelf cells remain blocked while searching, but a shelf is included
        when it is one of the requested goals. This lets callers find the
        nearest shelf or station with one breadth-first search.
        """

        self._validate_position(start, "start")
        if not goals:
            return {}

        distances: dict[Position, int] = {}
        queue: deque[tuple[Position, int]] = deque([(start, 0)])
        visited: set[Position] = {start}

        if start in goals:
            distances[start] = 0

        while queue and len(distances) < len(goals):
            current, current_distance = queue.popleft()
            if current in self._shelf_positions and current != start:
                continue

            for neighbor in self._walkable_neighbors(current, goals):
                if neighbor in visited:
                    continue

                visited.add(neighbor)
                if neighbor in goals:
                    distances[neighbor] = current_distance + 1
                queue.append((neighbor, current_distance + 1))

        return distances

    def is_walkable(self, position: Position, goal: Position | None = None) -> bool:
        """Return whether a position can be entered.

        A shelf cell is blocked unless it is the requested goal cell. The
        optional ``goal`` argument is used by BFS to allow entry onto the
        target shelf.
        """

        if not self._is_inside_warehouse(position):
            return False

        if goal is not None and position == goal:
            return True

        return position not in self._shelf_positions

    def get_neighbors(self, position: Position, goal: Position | None = None) -> tuple[Position, ...]:
        """Return walkable orthogonal neighbors of ``position``.

        Neighbors are returned in up, down, left, right order. The order does
        not affect BFS correctness, but it makes route selection deterministic
        when multiple shortest paths exist.
        """

        neighbors: list[Position] = []
        row, column = position

        for row_offset, column_offset in self._DIRECTIONS:
            neighbor = (row + row_offset, column + column_offset)
            if self.is_walkable(neighbor, goal):
                neighbors.append(neighbor)

        return tuple(neighbors)

    def _walkable_neighbors(
        self,
        position: Position,
        goals: set[Position],
    ) -> tuple[Position, ...]:
        """Return neighbors that can be traversed during a distance search."""

        row, column = position
        neighbors: list[Position] = []
        for row_offset, column_offset in self._DIRECTIONS:
            neighbor = (row + row_offset, column + column_offset)
            if not self._is_inside_warehouse(neighbor):
                continue
            if neighbor in self._shelf_positions and neighbor not in goals:
                continue
            neighbors.append(neighbor)
        return tuple(neighbors)

    def _is_inside_warehouse(self, position: Position) -> bool:
        """Return whether a position lies within the warehouse bounds."""

        row, column = position
        return 0 <= row < self.warehouse.rows and 0 <= column < self.warehouse.columns

    def _validate_position(self, position: Position, name: str) -> None:
        """Raise an error when a path request position is outside the grid."""

        if not self._is_inside_warehouse(position):
            raise ValueError(f"{name} position is outside the warehouse: {position}")

    @staticmethod
    def _reconstruct_path(
        parents: dict[Position, Position | None],
        goal: Position,
    ) -> tuple[Position, ...]:
        """Reconstruct a forward path from parent links."""

        path: list[Position] = []
        current: Position | None = goal

        while current is not None:
            path.append(current)
            current = parents[current]

        path.reverse()
        return tuple(path)
