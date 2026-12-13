"""Tests for station queues, service timing, and dispatch in the RMFS engine."""

from __future__ import annotations

import unittest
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


def _build_two_robot_warehouse() -> Warehouse:
    """Build a 5x5 warehouse with one station and two required shelves."""

    warehouse = Warehouse(rows=5, columns=5)
    warehouse.add_station(Station(station_id="S1", row=2, column=0))
    warehouse.add_shelf(Shelf(row=0, column=2, shelf_id="A", is_required=True))
    warehouse.add_shelf(Shelf(row=4, column=2, shelf_id="B", is_required=True))
    warehouse.add_robot(Robot(robot_id="R1", row=2, column=1))
    warehouse.add_robot(Robot(robot_id="R2", row=3, column=1))
    return warehouse


def _orders_from_required_shelves(warehouse: Warehouse) -> list[Order]:
    """Create one order line per required shelf, targeting every station."""

    station_ids = tuple(
        station.station_id
        for station in warehouse.stations
        if station.station_type.value == "picking"
    )
    lines = [
        OrderLine(
            line_id=f"LINE-{index}",
            shelf=shelf,
            target_station_ids=station_ids,
        )
        for index, shelf in enumerate(
            (shelf for shelf in warehouse.shelves if shelf.is_required),
            start=1,
        )
    ]
    return [Order(order_id="ORDER-TEST", lines=lines)]


class StationQueueTest(unittest.TestCase):
    """Verify queueing, FIFO service, and the 15 second service time."""

    def setUp(self) -> None:
        self.warehouse = _build_two_robot_warehouse()
        self.engine = SimulationEngine(
            self.warehouse,
            PathFinder(self.warehouse),
        )
        self.tasks = self.engine.run(_orders_from_required_shelves(self.warehouse))

    def _task_for_robot(self, robot_id: str) -> Task:
        return next(task for task in self.tasks if task.robot_id == robot_id)

    def test_service_duration_defaults_to_fifteen_seconds(self) -> None:
        self.assertEqual(self.engine.service_duration, 15.0)
        self.assertTrue(all(task.service_duration == 15.0 for task in self.tasks))

    def test_second_robot_waits_for_the_first_service(self) -> None:
        first = self._task_for_robot("R2")
        second = self._task_for_robot("R1")

        self.assertEqual(first.service_started_at, 9.0)
        self.assertEqual(first.queue_wait_time, 0.0)
        self.assertEqual(second.service_started_at, 26.0)
        self.assertEqual(second.queue_wait_time, 13.0)
        self.assertEqual(self.engine.statistics.total_queue_wait(), 13.0)

    def test_queue_wait_is_recorded_per_station_and_robot(self) -> None:
        self.assertEqual(
            self.engine.statistics.robot_statistics("R1").total_queue_wait_time,
            13.0,
        )
        self.assertEqual(
            self.engine.statistics.robot_statistics("R2").total_queue_wait_time,
            0.0,
        )
        self.assertEqual(
            self.engine.statistics.station_statistics("S1").total_queue_wait_time,
            13.0,
        )
        self.assertEqual(
            self.engine.statistics.station_statistics("S1").total_service_time,
            30.0,
        )

    def test_simulation_time_and_distance_include_queueing(self) -> None:
        self.assertEqual(self.engine.simulation_time, 48.0)
        self.assertEqual(self.engine.statistics.total_distance(), 23.0)
        self.assertTrue(all(task.phase is TaskPhase.COMPLETED for task in self.tasks))

    def test_robots_leave_the_station_cell_after_service(self) -> None:
        occupied = {
            (robot.position, robot.robot_id) for robot in self.warehouse.robots
        }
        self.assertEqual(len(occupied), len(self.warehouse.robots))
        self.assertNotIn(((2, 0), "R1"), occupied)
        self.assertNotIn(((2, 0), "R2"), occupied)


class StationChoiceTest(unittest.TestCase):
    """Verify the queue-aware station estimate and tie-breaking."""

    def setUp(self) -> None:
        self.warehouse = Warehouse(rows=5, columns=7)
        self.warehouse.add_station(Station(station_id="S1", row=2, column=0))
        self.warehouse.add_station(Station(station_id="S2", row=2, column=6))
        self.warehouse.add_shelf(Shelf(row=1, column=3, shelf_id="A"))
        self.warehouse.add_robot(Robot(robot_id="R1", row=2, column=3))
        self.engine = SimulationEngine(
            self.warehouse,
            PathFinder(self.warehouse),
        )

    def test_nearest_station_is_chosen_when_both_are_free(self) -> None:
        selected = self.engine.select_station((1, 3))

        self.assertIsNotNone(selected)
        self.assertEqual(selected.station_id, "S1")

    def test_queue_length_can_change_the_choice(self) -> None:
        queued_task = Task(
            task_id="TASK-QUEUED",
            order_id="ORDER-QUEUED",
            robot_id="R1",
            shelf_id="A",
            station_id="S1",
            phase=TaskPhase.AT_PICKING_STATION,
            original_shelf_position=(1, 3),
            shelf_is_carried=True,
            service_duration=15.0,
            failure_reason=None,
            line_id=None,
        )
        for _ in range(3):
            self.engine._station_waiting["S1"].append(queued_task)

        selected = self.engine.select_station((1, 3))

        self.assertIsNotNone(selected)
        self.assertEqual(selected.station_id, "S2")


class QueueReevaluationTest(unittest.TestCase):
    """Verify the 15 second re-evaluation policy with controlled state."""

    def setUp(self) -> None:
        self.warehouse = Warehouse(rows=5, columns=5)
        self.warehouse.add_station(Station(station_id="S1", row=0, column=2))
        self.warehouse.add_station(Station(station_id="S2", row=4, column=2))
        self.warehouse.add_shelf(Shelf(row=1, column=1, shelf_id="A"))
        self.warehouse.add_robot(Robot(robot_id="R1", row=1, column=2))
        self.warehouse.add_robot(Robot(robot_id="R2", row=2, column=2))
        self.engine = SimulationEngine(
            self.warehouse,
            PathFinder(self.warehouse),
        )
        self.engine.simulation_time = 25.0
        self.station = self.warehouse.stations[0]
        self.robot = self.warehouse.robots[0]
        self.shelf = self.warehouse.shelves[0]

    def _make_task(self, task_id: str, robot_id: str, station_id: str) -> Task:
        return Task(
            task_id=task_id,
            order_id="ORDER-QUEUE",
            robot_id=robot_id,
            shelf_id="A",
            station_id=station_id,
            phase=TaskPhase.AT_PICKING_STATION,
            original_shelf_position=(1, 1),
            shelf_is_carried=True,
            service_duration=15.0,
            failure_reason=None,
            line_id=None,
        )

    def _serve_and_queue(
        self,
        service_end: float,
        wait_started_at: float,
    ) -> Task:
        serving_task = self._make_task("TASK-SERVING", "R2", "S1")
        self.engine._station_serving["S1"] = serving_task
        self.engine._station_service_end["S1"] = service_end

        ahead_task = self._make_task("TASK-AHEAD", "R2", "S1")
        queued_task = self._make_task("TASK-QUEUED", "R1", "S1")
        queued_task.queue_wait_started_at = wait_started_at
        self.engine._station_waiting["S1"].append(ahead_task)
        self.engine._station_waiting["S1"].append(queued_task)
        return queued_task

    def test_switches_to_a_free_station_when_it_is_faster(self) -> None:
        queued_task = self._serve_and_queue(service_end=40.0, wait_started_at=10.0)

        self.engine._queue_check(
            queued_task,
            self.robot,
            self.shelf,
            self.station,
        )

        self.assertEqual(queued_task.station_id, "S2")
        self.assertIs(queued_task.phase, TaskPhase.MOVING_TO_STATION)
        self.assertEqual(
            self.engine._movement_destinations["TASK-QUEUED"],
            (4, 2),
        )
        self.assertTrue(self.engine._is_moving("TASK-QUEUED"))
        self.assertIsNone(self.engine._station_reserved["S2"])
        self.assertNotIn(queued_task, self.engine._station_waiting["S1"])
        self.assertEqual(queued_task.queue_wait_time, 15.0)
        self.assertEqual(
            self.engine.statistics.robot_statistics("R1").total_queue_wait_time,
            15.0,
        )

    def test_stays_in_the_queue_when_the_options_are_equal(self) -> None:
        queued_task = self._serve_and_queue(service_end=28.0, wait_started_at=10.0)
        queued_task.queue_wait_started_at = 25.0
        self.engine._station_waiting["S1"].popleft()

        self.engine._queue_check(
            queued_task,
            self.robot,
            self.shelf,
            self.station,
        )

        self.assertEqual(queued_task.station_id, "S1")
        self.assertIs(queued_task.phase, TaskPhase.AT_PICKING_STATION)
        self.assertEqual(self.engine.event_scheduler.pending_count(), 1)


class NineByNineQueueIntegrationTest(unittest.TestCase):
    """Run the full 9x9 layout with queueing enabled."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.warehouse = ExcelLoader().load(
            PROJECT_ROOT / "data" / "9x9_matrix.xlsx"
        )
        cls.engine = SimulationEngine(
            cls.warehouse,
            PathFinder(cls.warehouse),
        )
        cls.tasks = cls.engine.run(
            _orders_from_required_shelves(cls.warehouse)
        )

    def test_all_tasks_complete(self) -> None:
        self.assertEqual(len(self.tasks), 16)
        self.assertTrue(
            all(task.phase is TaskPhase.COMPLETED for task in self.tasks)
        )

    def test_queue_metrics_are_consistent(self) -> None:
        total_from_tasks = sum(task.queue_wait_time for task in self.tasks)

        self.assertGreaterEqual(total_from_tasks, 0.0)
        self.assertEqual(
            total_from_tasks,
            self.engine.statistics.total_queue_wait(),
        )

    def test_simulation_slows_down_compared_with_the_10_second_baseline(self) -> None:
        self.assertGreater(self.engine.simulation_time, 97.0)
        self.assertGreaterEqual(self.engine.statistics.total_distance(), 126.0)


if __name__ == "__main__":
    unittest.main()
