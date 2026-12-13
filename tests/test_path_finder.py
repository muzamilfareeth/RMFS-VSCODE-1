"""Tests for live shelf walkability in the RMFS path finder."""

from __future__ import annotations

import unittest
from pathlib import Path

from models.shelf import Shelf
from services.excel_loader import ExcelLoader
from services.path_finder import PathFinder

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class PathFinderLiveStateTest(unittest.TestCase):
    """Ensure the path finder follows shelves that move during a run."""

    def setUp(self) -> None:
        self.warehouse = ExcelLoader().load(
            PROJECT_ROOT / "data" / "9x9_matrix.xlsx"
        )
        self.path_finder = PathFinder(self.warehouse)

    def _shelf_with_free_neighbour(self) -> tuple[Shelf, tuple[int, int]]:
        shelf_cells = {shelf.position for shelf in self.warehouse.shelves}
        station_cells = {station.position for station in self.warehouse.stations}
        blocked = shelf_cells | station_cells

        for shelf in self.warehouse.shelves:
            row, column = shelf.position
            for row_offset, column_offset in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                candidate = (row + row_offset, column + column_offset)
                inside = (
                    0 <= candidate[0] < self.warehouse.rows
                    and 0 <= candidate[1] < self.warehouse.columns
                )
                if inside and candidate not in blocked:
                    return shelf, candidate

        self.fail("no shelf with a free neighbouring cell was found")

    def test_moved_shelf_updates_walkability(self) -> None:
        shelf, new_position = self._shelf_with_free_neighbour()
        old_position = shelf.position

        shelf.row, shelf.column = new_position
        self.path_finder.invalidate()

        self.assertTrue(self.path_finder.is_walkable(old_position))
        self.assertFalse(self.path_finder.is_walkable(new_position))

    def test_carried_shelf_frees_its_cell(self) -> None:
        shelf, _ = self._shelf_with_free_neighbour()
        original_position = shelf.position

        self.path_finder.set_shelf_carried(shelf, True)
        self.assertTrue(self.path_finder.is_walkable(original_position))

        self.path_finder.set_shelf_carried(shelf, False)
        self.assertFalse(self.path_finder.is_walkable(original_position))

    def test_cache_is_rebuilt_after_shelf_move(self) -> None:
        shelf, new_position = self._shelf_with_free_neighbour()
        old_position = shelf.position
        start = next(robot.position for robot in self.warehouse.robots)

        before = self.path_finder.find_path(start, old_position)
        self.assertTrue(before.found)

        shelf.row, shelf.column = new_position
        self.path_finder.invalidate()
        after = self.path_finder.find_path(start, old_position)

        self.assertTrue(after.found)
        self.assertGreaterEqual(len(after.path), 1)


if __name__ == "__main__":
    unittest.main()
