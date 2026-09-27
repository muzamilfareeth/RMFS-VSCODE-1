"""Breadth-first path finding for the RMFS warehouse grid.

This module calculates routes only. It does not move robots, update orders,
run reinforcement learning, or render the warehouse.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import TypeAlias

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

    def find_path(self, start: Position, goal: Position) -> PathResult:
        """Find the shortest walkable path from ``start`` to ``goal``.

        The returned path includes both the start and goal positions. If the
        goal cannot be reached, the result contains an empty path and a
        distance of ``None``.
        """

        self._validate_position(start, "start")
        self._validate_position(goal, "goal")

        if start == goal:
            return PathResult(found=True, path=(start,), distance=0)

        queue: deque[Position] = deque([start])
        visited: set[Position] = {start}
        parents: dict[Position, Position | None] = {start: None}

        while queue:
            current = queue.popleft()

            for neighbor in self.get_neighbors(current, goal):
                if neighbor in visited:
                    continue

                visited.add(neighbor)
                parents[neighbor] = current

                if neighbor == goal:
                    path = self._reconstruct_path(parents, goal)
                    return PathResult(
                        found=True,
                        path=path,
                        distance=len(path) - 1,
                    )

                queue.append(neighbor)

        return PathResult(found=False, path=(), distance=None)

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

        shelf_positions = {(shelf.row, shelf.column) for shelf in self.warehouse.shelves}
        return position not in shelf_positions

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
