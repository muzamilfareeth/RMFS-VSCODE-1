"""Tests for per-cell robot movement, occupancy, and deadlock handling."""

from __future__ import annotations

import unittest
from collections import defaultdict
from pathlib import Path

from models.orders import Order, OrderLine
from models.robot import Robot
from models.shelf import Shelf
from models.station import Station
from models.task import Task, TaskPhase
from models.warehouse import Warehouse
from services.excel_loader import ExcelLoader
from services.path_finder import PathFinder
from services.simulation_engine import SimulationEngine

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _make_task(
    task_id: str,
    robot_id: str,
    destination: tuple[int, int],
    phase: TaskPhase = TaskPhase.MOVING_TO_STATION,
) -> Task:
    """Create a minimal task for controlled movement tests."""

    return Task(
        task_id=task_id,
        order_id="ORDER-MOVEMENT",
        robot_id=robot_id,
        shelf_id="shelf-0-0",
        station_id="S1",
        phase=phase,
        original_shelf_position=destination,
        shelf_is_carried=False,
        service_duration=15.0,
        failure_reason=None,
        line_id=None,
    )


class PerCellMovementTest(unittest.TestCase):
    """Verify robots move exactly one cell per simulated second."""

    @classmethod
    def setUpClass(cls) -> None:
        warehouse = Warehouse(rows=5, columns=5)
        warehouse.add_station(Station(station_id="S1", row=2, column=0))
        warehouse.add_shelf(Shelf(row=0, column=2, shelf_id="A", is_required=True))
        warehouse.add_shelf(Shelf(row=4, column=2, shelf_id="B", is_required=True))
        warehouse.add_robot(Robot(robot_id="R1", row=2, column=1))
        warehouse.add_robot(Robot(robot_id="R2", row=3, column=1))
        order_lines = [
            OrderLine(
                line_id=f"LINE-{index}",
                shelf=shelf,
                target_station_ids=("S1",),
            )
            for index, shelf in enumerate(warehouse.shelves, start=1)
        ]
        engine = SimulationEngine(warehouse, PathFinder(warehouse))
        tasks = engine.run([Order(order_id="ORDER-MOVE", lines=order_lines)])
        cls.warehouse = warehouse
        cls.engine = engine
        cls.tasks = tasks

    def test_every_step_is_orthogonally_adjacent(self) -> None:
        self.assertGreater(len(self.engine.movement_events), 0)
        for event in self.engine.movement_events:
            distance = (
                abs(event.from_position[0] - event.to_position[0])
                + abs(event.from_position[1] - event.to_position[1])
            )
            self.assertEqual(distance, 1)

    def test_distance_equals_the_number_of_recorded_steps(self) -> None:
        self.assertEqual(
            self.engine.statistics.total_distance(),
            float(len(self.engine.movement_events)),
        )

    def test_step_times_are_whole_seconds(self) -> None:
        for event in self.engine.movement_events:
            self.assertEqual(event.simulation_time, int(event.simulation_time))

    def test_robot_events_form_a_continuous_track(self) -> None:
        last_position: dict[str, tuple[int, int]] = dict(
            self.engine.initial_robot_positions
        )
        for event in self.engine.movement_events:
            self.assertEqual(last_position[event.robot_id], event.from_position)
            last_position[event.robot_id] = event.to_position

    def test_no_two_robots_occupy_the_same_cell(self) -> None:
        positions: dict[str, tuple[int, int]] = dict(
            self.engine.initial_robot_positions
        )
        occupied: dict[tuple[int, int], str] = {
            position: robot_id for robot_id, position in positions.items()
        }
        events_by_time: dict[float, list] = defaultdict(list)
        for event in self.engine.movement_events:
            events_by_time[event.simulation_time].append(event)

        for simulation_time in sorted(events_by_time):
            for event in events_by_time[simulation_time]:
                self.assertEqual(positions[event.robot_id], event.from_position)
                del occupied[event.from_position]
                self.assertNotIn(event.to_position, occupied)
                occupied[event.to_position] = event.robot_id
                positions[event.robot_id] = event.to_position
            self.assertEqual(len(occupied), len(self.warehouse.robots))

    def test_carried_shelf_is_recorded_on_movement(self) -> None:
        carried = [
            event
            for event in self.engine.movement_events
            if event.carried_shelf_id is not None
        ]
        self.assertGreater(len(carried), 0)
        self.assertTrue(
            all(event.carried_shelf_id for event in carried)
        )

    def test_all_tasks_complete(self) -> None:
        self.assertTrue(
            all(task.phase is TaskPhase.COMPLETED for task in self.tasks)
        )


class DeadlockResolutionTest(unittest.TestCase):
    """Verify the lower-priority robot reroutes around a blocker."""

    def _engine_with_paths(
        self,
        rows: int,
        columns: int,
    ) -> SimulationEngine:
        warehouse = Warehouse(rows=rows, columns=columns)
        warehouse.add_robot(Robot(robot_id="R1", row=2, column=1))
        warehouse.add_robot(Robot(robot_id="R2", row=2, column=2))
        return SimulationEngine(warehouse, PathFinder(warehouse))

    def test_lower_priority_robot_reroutes(self) -> None:
        engine = self._engine_with_paths(5, 5)
        first = _make_task("TASK-R1", "R1", (2, 4))
        second = _make_task("TASK-R2", "R2", (2, 0))

        engine._task_paths["TASK-R1"] = ((2, 1), (2, 2), (2, 3), (2, 4))
        engine._task_path_index["TASK-R1"] = 0
        engine._movement_destinations["TASK-R1"] = (2, 4)
        engine._task_paths["TASK-R2"] = ((2, 2), (2, 1), (2, 0))
        engine._task_path_index["TASK-R2"] = 0
        engine._movement_destinations["TASK-R2"] = (2, 0)
        engine._active_robot_assignments["R1"] = first
        engine._active_robot_assignments["R2"] = second

        rescheduled = engine._resolve_deadlock(
            first,
            engine._robots_by_id["R1"],
            (2, 2),
        )

        self.assertFalse(rescheduled)
        rerouted = engine._task_paths["TASK-R2"]
        self.assertEqual(rerouted[0], (2, 2))
        self.assertNotEqual(rerouted[1:], ((2, 1), (2, 0)))
        self.assertNotIn((2, 1), rerouted)
        self.assertGreater(engine.event_scheduler.pending_count(), 0)

    def test_raises_when_no_reroute_exists(self) -> None:
        warehouse = Warehouse(rows=1, columns=5)
        warehouse.add_robot(Robot(robot_id="R1", row=0, column=1))
        warehouse.add_robot(Robot(robot_id="R2", row=0, column=2))
        engine = SimulationEngine(warehouse, PathFinder(warehouse))
        first = _make_task("TASK-R1", "R1", (0, 4))
        second = _make_task("TASK-R2", "R2", (0, 0))

        engine._task_paths["TASK-R1"] = ((0, 1), (0, 2), (0, 3), (0, 4))
        engine._task_path_index["TASK-R1"] = 0
        engine._movement_destinations["TASK-R1"] = (0, 4)
        engine._task_paths["TASK-R2"] = ((0, 2), (0, 1), (0, 0))
        engine._task_path_index["TASK-R2"] = 0
        engine._movement_destinations["TASK-R2"] = (0, 0)
        engine._active_robot_assignments["R1"] = first
        engine._active_robot_assignments["R2"] = second

        with self.assertRaisesRegex(RuntimeError, "deadlock"):
            engine._resolve_deadlock(
                first,
                engine._robots_by_id["R1"],
                (0, 2),
            )


class BigLayoutMovementTest(unittest.TestCase):
    """Run the wide layout to make sure per-cell traffic still completes."""

    @classmethod
    def setUpClass(cls) -> None:
        warehouse = ExcelLoader().load(
            PROJECT_ROOT / "data" / "static-area-splitup.xlsx"
        )
        required = [shelf for shelf in warehouse.shelves if shelf.is_required]
        station_ids = tuple(
            station.station_id
            for station in warehouse.stations
            if station.station_type.value == "picking"
        )
        order_lines = [
            OrderLine(
                line_id=f"LINE-{index}",
                shelf=shelf,
                target_station_ids=station_ids,
            )
            for index, shelf in enumerate(required, start=1)
        ]
        cls.engine = SimulationEngine(warehouse, PathFinder(warehouse))
        cls.tasks = cls.engine.run(
            [Order(order_id="ORDER-BIG", lines=order_lines)]
        )

    def test_all_tasks_complete(self) -> None:
        self.assertEqual(len(self.tasks), 408)
        self.assertTrue(
            all(task.phase is TaskPhase.COMPLETED for task in self.tasks)
        )

    def test_distance_matches_recording(self) -> None:
        self.assertEqual(
            self.engine.statistics.total_distance(),
            float(len(self.engine.movement_events)),
        )


if __name__ == "__main__":
    unittest.main()
