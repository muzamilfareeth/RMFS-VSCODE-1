"""Architecture skeleton for the RMFS simulation engine.

The simulation engine will coordinate orders, tasks, robots, shelves,
stations, and path requests. Execution behavior is intentionally excluded
from this skeleton.
"""

from __future__ import annotations

from collections import deque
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
        service_duration: float = 15.0,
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
        self._task_paths: dict[str, tuple[Position, ...]] = {}
        self._pending_move_distance: dict[str, int] = {}
        self._cell_occupancy: dict[Position, str] = {}
        self._station_serving: dict[str, Task | None] = {}
        self._station_service_end: dict[str, float | None] = {}
        self._station_waiting: dict[str, deque[Task]] = {}

        for station in warehouse.stations:
            if station.station_type is not StationType.PICKING:
                continue
            self._station_serving[station.station_id] = None
            self._station_service_end[station.station_id] = None
            self._station_waiting[station.station_id] = deque()
            self.statistics.register_station(station.station_id)

        for robot in self.warehouse.robots:
            self.statistics.register_robot(robot.robot_id)
            self._cell_occupancy[robot.position] = robot.robot_id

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
        """Select the picking station with the smallest estimated total time.

        The estimate combines the travel distance from ``start`` (normally the
        shelf), the remaining service of the robot currently at the station,
        the expected wait caused by every queued robot, and the service itself.
        Equal estimates prefer the shorter travel distance and then the lowest
        stable ``station_id``. ``None`` represents the no-reachable-picking-
        station case.
        """

        selected_station: Station | None = None
        selected_total: float | None = None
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

            total = self._station_estimate(station.station_id, distance)
            if (
                selected_station is None
                or selected_total is None
                or selected_distance is None
                or total < selected_total
                or (
                    total == selected_total
                    and (
                        distance < selected_distance
                        or (
                            distance == selected_distance
                            and station.station_id < selected_station.station_id
                        )
                    )
                )
            ):
                selected_station = station
                selected_total = total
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

    def _move_robot_to(self, robot: Robot, position: Position) -> None:
        """Place a robot on a cell and update cell occupancy."""

        self._release_cell(robot.position, robot.robot_id)
        robot.update_position(position[0], position[1])
        self._cell_occupancy[robot.position] = robot.robot_id

    def _release_cell(self, position: Position, robot_id: str) -> None:
        """Release a cell only when it is still owned by the given robot."""

        if self._cell_occupancy.get(position) == robot_id:
            del self._cell_occupancy[position]

    def _picking_stations(self) -> list[Station]:
        """Return the picking stations in warehouse order."""

        return [
            station
            for station in self.warehouse.stations
            if station.station_type is StationType.PICKING
        ]

    def _remaining_service_time(self, station_id: str) -> float:
        """Return how long the station still needs for its current service."""

        service_end = self._station_service_end.get(station_id)
        if service_end is None:
            return 0.0

        return max(0.0, service_end - self.simulation_time)

    def _queue_length(self, station_id: str) -> int:
        """Return the number of robots physically queued at a station."""

        return len(self._station_waiting.get(station_id, ()))

    def _station_is_free(self, station_id: str) -> bool:
        """Return whether a station is serving nobody and has no queue."""

        return (
            self._station_serving.get(station_id) is None
            and not self._station_waiting.get(station_id)
        )

    def _station_estimate(self, station_id: str, travel: int) -> float:
        """Estimate the total time to reach, wait for, and use a station."""

        return (
            travel
            + self._remaining_service_time(station_id)
            + self._queue_length(station_id) * self.service_duration
            + self.service_duration
        )

    def _station_exit_cell(self, station: Station) -> Position | None:
        """Return the adjacent cell used to enter and leave the station.

        The exit is the walkable neighbour closest to the warehouse centre,
        which points inward for stations placed on a wall.
        """

        candidates = self._adjacent_walkable_cells(station.position)
        if not candidates:
            return None

        centre_row = (self.warehouse.rows - 1) / 2
        centre_column = (self.warehouse.columns - 1) / 2
        return min(
            candidates,
            key=lambda cell: (
                (cell[0] - centre_row) ** 2 + (cell[1] - centre_column) ** 2,
                self._direction_rank(cell, station.position),
            ),
        )

    def _adjacent_walkable_cells(self, position: Position) -> list[Position]:
        """Return walkable orthogonal neighbours that are not stations."""

        station_positions = {station.position for station in self.warehouse.stations}
        cells: list[Position] = []
        row, column = position
        for row_offset, column_offset in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            cell = (row + row_offset, column + column_offset)
            if cell in station_positions:
                continue
            if not self.path_finder.is_walkable(cell):
                continue
            cells.append(cell)
        return cells

    @staticmethod
    def _direction_rank(cell: Position, origin: Position) -> int:
        """Return a stable rank for a neighbour direction."""

        rank_by_offset = {
            (-1, 0): 0,
            (1, 0): 1,
            (0, -1): 2,
            (0, 1): 3,
        }
        offset = (cell[0] - origin[0], cell[1] - origin[1])
        return rank_by_offset.get(offset, 4)

    def _station_queue_cells(self, station: Station) -> tuple[Position, ...]:
        """Return queue cells ordered from the station outward.

        The inward neighbour is reserved as the exit, so it is not used for
        waiting. The remaining neighbours form the first queue slots and BFS
        supplies additional slots behind them when the queue grows.
        """

        exit_cell = self._station_exit_cell(station)
        direct_cells = tuple(
            cell
            for cell in self._adjacent_walkable_cells(station.position)
            if cell != exit_cell
        )
        ordered: list[Position] = list(direct_cells)
        seen: set[Position] = {station.position, exit_cell, *direct_cells}

        frontier: deque[Position] = deque(direct_cells)
        station_positions = {station.position for station in self.warehouse.stations}
        while frontier and len(ordered) < 64:
            current = frontier.popleft()
            row, column = current
            for row_offset, column_offset in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                cell = (row + row_offset, column + column_offset)
                if cell in seen or cell in station_positions:
                    continue
                if not self.path_finder.is_walkable(cell):
                    continue
                seen.add(cell)
                ordered.append(cell)
                frontier.append(cell)

        return tuple(ordered)

    def _assign_queue_cell(self, station: Station) -> Position | None:
        """Return the first free queue cell for a station, if one exists."""

        for cell in self._station_queue_cells(station):
            if cell not in self._cell_occupancy:
                return cell
        return None

    def _nearest_free_station(
        self,
        start: Position,
        exclude_station_id: str,
    ) -> tuple[Station | None, int | None]:
        """Return the nearest free picking station and its travel distance."""

        free_stations = [
            station
            for station in self._picking_stations()
            if station.station_id != exclude_station_id
            and self._station_is_free(station.station_id)
        ]
        if not free_stations:
            return None, None

        distances = self.path_finder.find_distances(
            start,
            {station.position for station in free_stations},
        )
        selected_station: Station | None = None
        selected_distance: int | None = None
        for station in free_stations:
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

        return selected_station, selected_distance

    def _record_queue_wait_segment(self, task: Task, station_id: str) -> float:
        """Accumulate queue waiting since the task first found the station busy."""

        if task.queue_wait_started_at is None:
            return 0.0

        wait = self.simulation_time - task.queue_wait_started_at
        task.queue_wait_time += wait
        task.queue_wait_started_at = None
        if task.robot_id is not None:
            self.statistics.record_queue_wait(task.robot_id, wait)
        self.statistics.record_station_queue_wait(station_id, wait)
        return wait

    def _start_service(
        self,
        task: Task,
        robot: Robot,
        shelf: Shelf,
        station: Station,
    ) -> None:
        """Move a robot into the station cell and begin its service."""

        station_id = station.station_id
        self.event_scheduler.cancel(task.task_id)
        self._station_serving[station_id] = task
        self._station_service_end[station_id] = (
            self.simulation_time + self.service_duration
        )
        self._move_robot_to(robot, station.position)
        robot.set_status(RobotStatus.WAITING)
        shelf.row, shelf.column = station.position
        self._transition_task(task)
        task.service_started_at = self.simulation_time
        self._record_queue_wait_segment(task, station_id)
        self._record_event("service_started")
        self.statistics.record_station_service(station_id, self.service_duration)
        self._schedule_task(task, self.service_duration)

    def _handle_station_arrival(
        self,
        task: Task,
        robot: Robot,
        shelf: Shelf,
        station: Station,
    ) -> None:
        """Start service or join the station queue after arriving."""

        self._record_event("station_reached")
        station_id = station.station_id
        task.phase = TaskPhase.AT_PICKING_STATION
        if self._station_is_free(station_id):
            self._start_service(task, robot, shelf, station)
            return

        cell = robot.position
        if cell == station.position:
            cell = self._assign_queue_cell(station)
            if cell is None:
                raise RuntimeError(
                    f"no queue cell available at station {station_id}"
                )
            self._move_robot_to(robot, cell)

        shelf.row, shelf.column = robot.position
        robot.set_status(RobotStatus.WAITING)
        self._station_waiting[station_id].append(task)
        if task.queue_wait_started_at is None:
            task.queue_wait_started_at = self.simulation_time
        self._record_event("queued_at_station")
        self._queue_check(task, robot, shelf, station)

    def _queue_check(
        self,
        task: Task,
        robot: Robot,
        shelf: Shelf,
        station: Station,
    ) -> None:
        """Re-evaluate whether waiting at the current station is still best."""

        station_id = station.station_id
        waiting = self._station_waiting.get(station_id)
        if waiting is None or task not in waiting:
            return

        self._record_event("queue_rechecked")
        queue_position = waiting.index(task) + 1
        stay_cost = (
            self._remaining_service_time(station_id)
            + (queue_position - 1) * self.service_duration
            + self.service_duration
        )
        target, travel = self._nearest_free_station(
            robot.position,
            exclude_station_id=station_id,
        )
        if target is not None and travel is not None:
            move_cost = travel + self.service_duration
            if move_cost < stay_cost:
                self._switch_station(task, robot, target, travel)
                return

        self._schedule_task(task, self.service_duration)

    def _switch_station(
        self,
        task: Task,
        robot: Robot,
        target: Station,
        travel: int,
    ) -> None:
        """Leave the current queue and travel to a better free station."""

        current_id = task.station_id
        if current_id is None:
            raise ValueError("queued task must have a station_id")

        self._station_waiting[current_id].remove(task)
        self._release_cell(robot.position, robot.robot_id)
        self._record_queue_wait_segment(task, current_id)
        task.station_id = target.station_id
        task.phase = TaskPhase.MOVING_TO_STATION
        robot.set_status(RobotStatus.MOVING)
        self._pending_move_distance[task.task_id] = travel
        self._record_event("station_switched")
        self._schedule_task(task, max(1, travel))

    def _advance_station_queue(self, station: Station) -> None:
        """Start serving the next waiting robot, if there is one."""

        waiting = self._station_waiting.get(station.station_id)
        if not waiting:
            return

        next_task = waiting.popleft()
        if next_task.robot_id is None:
            raise ValueError("queued task must have a robot_id")
        next_robot = self._get_robot_by_id(next_task.robot_id)
        next_shelf = self._get_shelf_by_id(next_task.shelf_id)
        self._start_service(next_task, next_robot, next_shelf, station)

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
                expected_phase=task.phase,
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
                event_task = scheduled_task.task
                if (
                    scheduled_task.expected_phase is not None
                    and event_task.phase is not scheduled_task.expected_phase
                ):
                    continue
                self._execute_scheduled_phase(event_task)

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

            self._task_paths[task.task_id] = to_shelf.path
            self._transition_task(task)
            robot.set_status(RobotStatus.MOVING)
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
            path = self._task_paths.pop(task.task_id, ())
            if path:
                self._move_robot_to(robot, path[-1])
            self.statistics.record_distance(robot.robot_id, max(0, len(path) - 1))
            robot.set_status(RobotStatus.IDLE)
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

            self._task_paths[task.task_id] = to_station.path
            self._transition_task(task)
            robot.set_status(RobotStatus.MOVING)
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
            path = self._task_paths.pop(task.task_id, None)
            if path is not None:
                distance = max(0, len(path) - 1)
            else:
                distance = self._pending_move_distance.pop(task.task_id, 0)

            if self._station_is_free(station.station_id):
                arrival = station.position
            else:
                arrival = self._assign_queue_cell(station)
                if arrival is None:
                    raise RuntimeError(
                        f"no queue cell available at station {station.station_id}"
                    )

            self._move_robot_to(robot, arrival)
            self.statistics.record_distance(robot.robot_id, distance)
            self._handle_station_arrival(task, robot, shelf, station)
            return

        if task.phase is TaskPhase.AT_PICKING_STATION:
            self._queue_check(task, robot, shelf, station)
            return

        if task.phase is TaskPhase.SERVICING:
            task.service_completed_at = self.simulation_time
            self.statistics.record_service_time(robot.robot_id, self.service_duration)
            self.path_finder.set_shelf_carried(shelf, True)
            self._record_event("service_completed")
            station_id = station.station_id
            self._station_serving[station_id] = None
            self._station_service_end[station_id] = None
            self._release_cell(station.position, robot.robot_id)
            self._advance_station_queue(station)
            to_original_position = self.path_finder.find_path(
                station.position,
                task.original_shelf_position,
            )
            if not to_original_position.found:
                self._fail_task(task, "no path from station to original shelf position")
                return

            self._task_paths[task.task_id] = to_original_position.path
            self._transition_task(task)
            robot.set_status(RobotStatus.MOVING)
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
            path = self._task_paths.pop(task.task_id, ())
            if path:
                self._move_robot_to(robot, path[-1])
            self.statistics.record_distance(robot.robot_id, max(0, len(path) - 1))
            robot.set_status(RobotStatus.IDLE)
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
                if (
                    scheduled_task.expected_phase is not None
                    and task.phase is not scheduled_task.expected_phase
                ):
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

        if self._active_tasks:
            raise RuntimeError("simulation stalled while tasks were still active")

        if failed_tasks:
            raise RuntimeError(
                f"{len(failed_tasks)} required shelf task(s) failed"
            )

        return completed_tasks
