"""Architecture skeleton for the RMFS simulation engine.

The simulation engine will coordinate orders, tasks, robots, shelves,
stations, and path requests. Execution behavior is intentionally excluded
from this skeleton.
"""

from __future__ import annotations

from typing import Iterable

from models.orders import Order, OrderLine
from models.robot import Robot, RobotStatus
from models.shelf import Shelf
from models.station import Station, StationType
from models.task import Position, Task, TaskPhase
from models.warehouse import Warehouse

from simulation.event_scheduler import EventScheduler
from simulation.phase_duration import PhaseDurationService
from simulation.scheduled_task import ScheduledTask
from simulation.statistics import SimulationStatistics
from simulation.task_transition import TaskTransitionService

from .event_store import Event, EventStore
from .path_finder import PathFinder


class SimulationEngine:
    """Coordinate RMFS task execution through explicit service boundaries.

    The engine owns orchestration state and configuration. It will later
    coordinate task lifecycle transitions, robot assignment, station
    selection, path requests, simulation time, and domain-state updates.

    It does not implement BFS, robot movement, event recording, PPO, or
    statistics calculation.

    Args:
        warehouse: Current physical RMFS warehouse state.
        path_finder: Service used to calculate robot routes.
        lift_duration: Time required to lift a shelf, in simulation seconds.
        service_duration: Time required for station service, in simulation
            seconds.
    """

    def __init__(
        self,
        warehouse: Warehouse,
        path_finder: PathFinder,
        lift_duration: float = 3.0,
        service_duration: float = 10.0,
    ) -> None:
        """Initialize the simulation engine dependencies and configuration."""

        self.warehouse: Warehouse = warehouse
        self.path_finder: PathFinder = path_finder
        self.lift_duration: float = lift_duration
        self.service_duration: float = service_duration
        self.simulation_time: float = 0.0
        self.event_store: EventStore = EventStore()
        self.event_scheduler: EventScheduler = EventScheduler()
        self.statistics: SimulationStatistics = SimulationStatistics()
        self.task_transition_service: TaskTransitionService = TaskTransitionService()
        self.phase_duration_service: PhaseDurationService = PhaseDurationService()
        self._active_tasks: dict[str, Task] = {}
        self._active_robot_assignments: dict[str, Task] = {}
        self._assigned_shelves: set[str] = set()

        for robot in self.warehouse.robots:
            self.statistics.register_robot(robot.robot_id)

    def create_task(
        self,
        order: Order,
        order_line: OrderLine,
        robot: Robot,
        shelf: Shelf,
        station: Station,
    ) -> Task:
        """Create the mission state for one shelf fulfillment request.

        This method defines the task-creation boundary. It will associate the
        order line with stable entity identities and capture the shelf's
        original position before transport begins.
        """

        shelf_id = shelf.shelf_id or f"shelf-{shelf.row}-{shelf.column}"
        if shelf.shelf_id is None:
            shelf.shelf_id = shelf_id
        if order_line.shelf_id is not None and order_line.shelf_id != shelf_id:
            raise ValueError("order_line shelf_id does not match the provided shelf")

        task_id = f"TASK-{order.order_id}"
        if order_line.line_id is not None:
            task_id = f"{task_id}-{order_line.line_id}"

        return Task(
            task_id=task_id,
            order_id=order.order_id,
            robot_id=robot.robot_id,
            shelf_id=shelf_id,
            station_id=station.station_id,
            phase=TaskPhase.CREATED,
            original_shelf_position=(shelf.row, shelf.column),
            shelf_is_carried=False,
            service_duration=self.service_duration,
            failure_reason=None,
            line_id=order_line.line_id,
            started_at=None,
            service_started_at=None,
            service_completed_at=None,
            completed_at=None,
            failed_at=None,
        )

    def select_robot(self, shelf: Shelf) -> Robot | None:
        """Select the nearest idle robot for a shelf request.

        Selection will use BFS path distance through ``path_finder`` and will
        break equal-distance ties by the lowest stable ``robot_id``. ``None``
        represents the no-available-reachable-robot case.
        """

        selected_robot: Robot | None = None
        selected_distance: int | None = None
        distances = self.path_finder.find_distances(
            shelf.position,
            {robot.position for robot in self.warehouse.robots},
        )

        for robot in self.warehouse.robots:
            if robot.status is not RobotStatus.IDLE:
                continue

            distance = distances.get(robot.position)
            if distance is None:
                continue

            if (
                selected_robot is None
                or selected_distance is None
                or distance < selected_distance
                or (
                    distance == selected_distance
                    and robot.robot_id < selected_robot.robot_id
                )
            ):
                selected_robot = robot
                selected_distance = distance

        return selected_robot

    def select_station(self, start: Position) -> Station | None:
        """Select the nearest reachable picking station from a position.

        Selection will use BFS path distance and will break equal-distance
        ties by the lowest stable ``station_id``. ``None`` represents the no-
        reachable-picking-station case.
        """

        selected_station: Station | None = None
        selected_distance: int | None = None
        picking_stations = [
            station
            for station in self.warehouse.stations
            if station.station_type is StationType.PICKING
        ]
        distances = self.path_finder.find_distances(
            start,
            {station.position for station in picking_stations},
        )

        for station in picking_stations:
            distance = distances.get(station.position)
            if distance is None:
                continue

            if (
                selected_station is None
                or selected_distance is None
                or distance < selected_distance
                or (
                    distance == selected_distance
                    and station.station_id < selected_station.station_id
                )
            ):
                selected_station = station
                selected_distance = distance

        return selected_station

    def _select_nearest_required_shelf(
        self,
        robot: Robot,
        pending_required_shelves: list[tuple[Order, OrderLine, Shelf]],
    ) -> tuple[Order, OrderLine, Shelf] | None:
        """Select the nearest pending required shelf for a robot using BFS."""

        selected_request: tuple[Order, OrderLine, Shelf] | None = None
        selected_distance: int | None = None
        distances = self.path_finder.find_distances(
            robot.position,
            {request[2].position for request in pending_required_shelves},
        )

        for request in pending_required_shelves:
            shelf = request[2]
            distance = distances.get(shelf.position)
            if distance is None:
                continue

            if (
                selected_request is None
                or selected_distance is None
                or distance < selected_distance
                or (
                    distance == selected_distance
                    and (shelf.shelf_id or "")
                    < (selected_request[2].shelf_id or "")
                )
            ):
                selected_request = request
                selected_distance = distance

        return selected_request

    def _get_robot_by_id(self, robot_id: str) -> Robot:
        """Return the warehouse robot with the given identifier."""

        for robot in self.warehouse.robots:
            if robot.robot_id == robot_id:
                return robot

        raise ValueError(f"robot not found: {robot_id}")

    def _get_shelf_by_id(self, shelf_id: str) -> Shelf:
        """Return the warehouse shelf with the given identifier."""

        for shelf in self.warehouse.shelves:
            resolved_shelf_id = shelf.shelf_id or f"shelf-{shelf.row}-{shelf.column}"
            if resolved_shelf_id == shelf_id:
                return shelf

        raise ValueError(f"shelf not found: {shelf_id}")

    def _get_station_by_id(self, station_id: str) -> Station:
        """Return the warehouse station with the given identifier."""

        for station in self.warehouse.stations:
            if station.station_id == station_id:
                return station

        raise ValueError(f"station not found: {station_id}")

    def _reserve_robot(self, task: Task) -> None:
        """Reserve the task's robot for future execution."""

        if task.robot_id is None:
            raise ValueError("task must have a robot_id before reservation")
        if task.robot_id in self._active_robot_assignments:
            raise ValueError(f"robot already reserved: {task.robot_id}")

        self._active_robot_assignments[task.robot_id] = task

    def _register_active_task(self, task: Task) -> None:
        """Register a task as active for future parallel execution."""

        if task.task_id in self._active_tasks:
            raise ValueError(f"task already active: {task.task_id}")

        self._active_tasks[task.task_id] = task

    def _remove_active_task(self, task_id: str) -> None:
        """Remove a task from the active-task registry."""

        self._active_tasks.pop(task_id, None)

    def _is_task_active(self, task_id: str) -> bool:
        """Return whether a task is currently registered as active."""

        return task_id in self._active_tasks

    def _release_robot(self, robot_id: str) -> None:
        """Release a robot from its active task reservation."""

        self._active_robot_assignments.pop(robot_id, None)

    def _reserve_shelf(self, shelf_id: str) -> None:
        """Reserve a shelf for one future task."""

        if shelf_id in self._assigned_shelves:
            raise ValueError(f"shelf already reserved: {shelf_id}")

        self._assigned_shelves.add(shelf_id)

    def _release_shelf(self, shelf_id: str) -> None:
        """Release a shelf from its active task reservation."""

        self._assigned_shelves.discard(shelf_id)

    def _robot_is_available(self, robot: Robot) -> bool:
        """Return whether a robot is idle and has no active assignment."""

        return (
            robot.status is RobotStatus.IDLE
            and robot.robot_id not in self._active_robot_assignments
        )

    def _shelf_is_assigned(self, shelf_id: str) -> bool:
        """Return whether a shelf has an active task reservation."""

        return shelf_id in self._assigned_shelves

    def _advance_time(self, seconds: float) -> None:
        """Advance the global simulation clock by a non-negative duration."""

        if seconds < 0:
            raise ValueError("seconds must be greater than or equal to 0")

        self.simulation_time += seconds

    def _move_robot_along_path(
        self,
        robot: Robot,
        path: tuple[Position, ...],
    ) -> None:
        """Move a robot along a path without advancing simulation time."""

        robot.set_status(RobotStatus.MOVING)

        for row, column in path[1:]:
            robot.update_position(row, column)

        robot.set_status(RobotStatus.IDLE)
        self.statistics.record_distance(robot.robot_id, len(path) - 1)

    def _transition_task(self, task: Task) -> None:
        """Advance a task through its next valid lifecycle phase."""

        next_phase = self.task_transition_service.next_phase(task.phase)
        if next_phase is None:
            raise ValueError(f"task has no next phase from {task.phase}")
        task.phase = next_phase

    def _advance_task_phase_duration(self, phase: TaskPhase) -> None:
        """Advance simulation time using the configured phase duration."""

        self._advance_time(
            self.phase_duration_service.duration_for_phase(
                phase,
                lift_duration=self.lift_duration,
                service_duration=self.service_duration,
            )
        )

    def _schedule_task(self, task: Task, delay: float = 0.0) -> None:
        """Schedule the next lifecycle event for a task."""

        self.event_scheduler.schedule(
            ScheduledTask(
                task=task,
                next_event_time=self.simulation_time + delay,
            )
        )

    def _record_event(self, event_type: str) -> None:
        """Record an event at the current simulation time."""

        self.event_store.record(
            Event(
                event_type=event_type,
                simulation_time=self.simulation_time,
            )
        )

    def execute_task(self, task: Task) -> None:
        """Execute one task through sequentially scheduled lifecycle events."""

        if task.robot_id is None:
            raise ValueError("task must have a robot_id before execution")
        if task.station_id is None:
            raise ValueError("task must have a station_id before execution")
        if task.original_shelf_position is None:
            raise ValueError("task must have an original shelf position before execution")

        self._schedule_task(task)

        while self.event_scheduler.pending_count() > 0:
            next_event_time = self.event_scheduler.advance_time()
            if next_event_time is None:
                break

            self.simulation_time = next_event_time
            for scheduled_task in self.event_scheduler.pop_ready_tasks(
                self.simulation_time
            ):
                self._execute_scheduled_phase(scheduled_task.task)

    def _execute_scheduled_phase(self, task: Task) -> None:
        """Execute one ready phase and schedule its successor when needed."""

        if task.robot_id is None or task.station_id is None:
            raise ValueError("scheduled task must have robot and station identifiers")
        if task.original_shelf_position is None:
            raise ValueError("scheduled task must have an original shelf position")

        robot = self._get_robot_by_id(task.robot_id)
        shelf = self._get_shelf_by_id(task.shelf_id)
        station = self._get_station_by_id(task.station_id)

        if task.phase is TaskPhase.CREATED:
            task.started_at = self.simulation_time
            self._record_event("task_started")
            self._transition_task(task)
            self._record_event("robot_assigned")
            self._schedule_task(task)
            return

        if task.phase is TaskPhase.ROBOT_ASSIGNED:
            to_shelf = self.path_finder.find_path(robot.position, shelf.position)
            if not to_shelf.found:
                self._fail_task(task, "no path from robot to shelf")
                return

            self._transition_task(task)
            self._move_robot_along_path(robot, to_shelf.path)
            self._schedule_task(
                task,
                self.phase_duration_service.duration_for_phase(
                    TaskPhase.MOVING_TO_SHELF,
                    movement_distance=len(to_shelf.path) - 1,
                    lift_duration=self.lift_duration,
                    service_duration=self.service_duration,
                ),
            )
            return

        if task.phase is TaskPhase.MOVING_TO_SHELF:
            self._record_event("shelf_reached")
            self._transition_task(task)
            self._schedule_task(
                task,
                self.phase_duration_service.duration_for_phase(
                    TaskPhase.SHELF_PICKED,
                    lift_duration=self.lift_duration,
                    service_duration=self.service_duration,
                ),
            )
            return

        if task.phase is TaskPhase.SHELF_PICKED:
            task.shelf_is_carried = True
            self.path_finder.set_shelf_carried(shelf, True)
            self._record_event("shelf_picked")
            to_station = self.path_finder.find_path(robot.position, station.position)
            if not to_station.found:
                self._fail_task(task, "no path from robot to station")
                return

            self._transition_task(task)
            self._move_robot_along_path(robot, to_station.path)
            self._schedule_task(
                task,
                self.phase_duration_service.duration_for_phase(
                    TaskPhase.MOVING_TO_STATION,
                    movement_distance=len(to_station.path) - 1,
                    lift_duration=self.lift_duration,
                    service_duration=self.service_duration,
                ),
            )
            return

        if task.phase is TaskPhase.MOVING_TO_STATION:
            shelf.row = station.row
            shelf.column = station.column
            self.path_finder.set_shelf_carried(shelf, False)
            self._transition_task(task)
            self._record_event("station_reached")
            self._transition_task(task)
            task.service_started_at = self.simulation_time
            self._record_event("service_started")
            self._schedule_task(
                task,
                self.phase_duration_service.duration_for_phase(
                    TaskPhase.SERVICING,
                    lift_duration=self.lift_duration,
                    service_duration=self.service_duration,
                ),
            )
            return

        if task.phase is TaskPhase.SERVICING:
            task.service_completed_at = self.simulation_time
            self.statistics.record_service_time(robot.robot_id, self.service_duration)
            self.path_finder.set_shelf_carried(shelf, True)
            self._record_event("service_completed")
            to_original_position = self.path_finder.find_path(
                station.position,
                task.original_shelf_position,
            )
            if not to_original_position.found:
                self._fail_task(task, "no path from station to original shelf position")
                return

            self._transition_task(task)
            self._move_robot_along_path(robot, to_original_position.path)
            self._schedule_task(
                task,
                self.phase_duration_service.duration_for_phase(
                    TaskPhase.RETURNING_SHELF,
                    movement_distance=len(to_original_position.path) - 1,
                    lift_duration=self.lift_duration,
                    service_duration=self.service_duration,
                ),
            )
            return

        if task.phase is TaskPhase.RETURNING_SHELF:
            shelf.row, shelf.column = task.original_shelf_position
            self.path_finder.set_shelf_carried(shelf, False)
            self._transition_task(task)
            self._schedule_task(
                task,
                self.phase_duration_service.duration_for_phase(
                    TaskPhase.SHELF_PICKED,
                    lift_duration=self.lift_duration,
                    service_duration=self.service_duration,
                ),
            )
            return

        if task.phase is TaskPhase.SHELF_RETURNED:
            task.shelf_is_carried = False
            self._transition_task(task)
            self._record_event("shelf_returned")
            task.completed_at = self.simulation_time
            self.statistics.record_task_completed(robot.robot_id)
            self._record_event("task_completed")
            return

        raise ValueError(f"unsupported scheduled task phase: {task.phase}")

    def _fail_task(self, task: Task, reason: str) -> None:
        """Mark a scheduled task as failed and record its failure event."""

        task.phase = TaskPhase.FAILED
        task.failed_at = self.simulation_time
        task.failure_reason = reason
        self._record_event("task_failed")

    def run(self, orders: Iterable[Order]) -> list[Task]:
        """Execute tasks for every required shelf referenced by ``orders``."""

        pending_required_shelves: list[tuple[Order, OrderLine, Shelf]] = []
        pending_shelf_ids: set[str] = set()

        for order in orders:
            for order_line in order.lines:
                if order_line.shelf is not None:
                    shelf = order_line.shelf
                elif order_line.shelf_id is not None:
                    shelf = self._get_shelf_by_id(order_line.shelf_id)
                else:
                    continue

                shelf_id = shelf.shelf_id or f"shelf-{shelf.row}-{shelf.column}"
                if not shelf.is_required or shelf_id in pending_shelf_ids:
                    continue

                pending_shelf_ids.add(shelf_id)
                pending_required_shelves.append((order, order_line, shelf))

        completed_tasks: list[Task] = []
        failed_tasks: list[Task] = []

        def schedule_available_tasks() -> None:
            """Assign and schedule work for every currently available robot."""

            for robot in self.warehouse.robots:
                if not self._robot_is_available(robot):
                    continue

                request = self._select_nearest_required_shelf(
                    robot,
                    pending_required_shelves,
                )
                if request is None:
                    continue

                order, order_line, shelf = request
                station = self.select_station(shelf.position)
                if station is None:
                    raise RuntimeError(
                        "required shelf has no reachable picking station"
                    )

                task = self.create_task(order, order_line, robot, shelf, station)
                self._register_active_task(task)
                self._reserve_robot(task)
                self._reserve_shelf(task.shelf_id)
                pending_required_shelves.remove(request)
                self._schedule_task(task)

        schedule_available_tasks()

        while (
            pending_required_shelves
            or self.event_scheduler.pending_count() > 0
            or self._active_tasks
        ):
            if self.event_scheduler.pending_count() == 0:
                schedule_available_tasks()
                if self.event_scheduler.pending_count() == 0:
                    if pending_required_shelves:
                        raise RuntimeError(
                            "required shelves remain but no available robot can reach them"
                        )
                    break

            next_event_time = self.event_scheduler.advance_time()
            if next_event_time is None:
                break

            self.simulation_time = next_event_time
            ready_tasks = self.event_scheduler.pop_ready_tasks(
                self.simulation_time
            )

            for scheduled_task in ready_tasks:
                task = scheduled_task.task
                if not self._is_task_active(task.task_id):
                    continue

                self._execute_scheduled_phase(task)

                if task.phase is TaskPhase.COMPLETED:
                    self._remove_active_task(task.task_id)
                    if task.robot_id is not None:
                        self._release_robot(task.robot_id)
                    self._release_shelf(task.shelf_id)
                    completed_tasks.append(task)
                elif task.phase is TaskPhase.FAILED:
                    self._remove_active_task(task.task_id)
                    if task.robot_id is not None:
                        self._release_robot(task.robot_id)
                    self._release_shelf(task.shelf_id)
                    failed_tasks.append(task)

            schedule_available_tasks()

        if failed_tasks:
            raise RuntimeError(
                f"{len(failed_tasks)} required shelf task(s) failed"
            )

        return completed_tasks
