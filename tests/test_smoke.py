"""Smoke regression tests for the RMFS simulation baseline."""

from __future__ import annotations

import unittest
from pathlib import Path

from models.orders import Order, OrderLine
from services.excel_loader import ExcelLoader
from services.path_finder import PathFinder
from services.simulation_engine import SimulationEngine

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class NineByNineSmokeTest(unittest.TestCase):
    """Lock in the verified baseline results for the 9x9 test layout."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.warehouse = ExcelLoader().load(PROJECT_ROOT / "data" / "9x9_matrix.xlsx")
        cls.required = [shelf for shelf in cls.warehouse.shelves if shelf.is_required]
        cls.picking_stations = [
            station
            for station in cls.warehouse.stations
            if station.station_type.value == "picking"
        ]

    def test_layout_entities(self) -> None:
        self.assertEqual(len(self.required), 16)
        self.assertEqual(len(self.warehouse.robots), 4)
        self.assertEqual(len(self.picking_stations), 4)

    def test_simulation_baseline(self) -> None:
        station_ids = tuple(
            station.station_id for station in self.picking_stations
        )
        order_lines = [
            OrderLine(
                line_id=f"LINE-{index}",
                shelf=shelf,
                target_station_ids=station_ids,
            )
            for index, shelf in enumerate(self.required, start=1)
        ]

        engine = SimulationEngine(self.warehouse, PathFinder(self.warehouse))
        tasks = engine.run([Order(order_id="ORDER-SMOKE", lines=order_lines)])

        self.assertEqual(len(tasks), 16)
        self.assertEqual(engine.simulation_time, 146.0)
        self.assertEqual(engine.statistics.total_distance(), 176.0)
        self.assertEqual(engine.statistics.total_queue_wait(), 0.0)
        self.assertTrue(
            all(task.phase.value == "completed" for task in tasks)
        )


if __name__ == "__main__":
    unittest.main()
