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
from simulation.motion import MovementEvent
from simulation.phase_duration import PhaseDurationService
from simulation.scheduled_task import ScheduledTask
from simulation.statistics import SimulationStatistics
from simulation.task_transition import TaskTransitionService

from .event_store import Event, EventStore
from .path_finder import PathFinder


class SimulationEngine:
    """Coordinate RMFS task execution through explicit service boundaries.

    The engine owns orchestration state: task lifecycle transitions, robot
    assignment, station selection, per-cell movement and occupancy, station
    queues, simulation time, and event recording. Route calculation, phase
    duration rules, statistics, and reporting remain in their own services.

    Args:
        warehouse: Current physical RMFS warehouse state.
        path_finder: Service used to calculate robot routes.
        lift_duration: Time required to lift a shelf, in simulation seconds.
        service_duration: Time required for station service, in simulation
            seconds.
        deadlock_timeout: How long a robot may be blocked before rerouting,
            in simulation seconds.
    """

    def __init__(
        self,
        warehouse: Warehouse,
        path_finder: PathFinder,
        lift_duration: float = 3.0,
        service_duration: float = 15.0,
        deadlock_timeout: float = 15.0,
    ) -> None:
        """Initialize the simulation engine dependencies and configuration."""

        self.warehouse: Warehouse = warehouse
        self.path_finder: PathFinder = path_finder
        self.lift_duration: float = lift_duration
        self.service_duration: float = service_duration
        self.deadlock_timeout: float = deadlock_timeout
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
        self._task_path_index: dict[str, int] = {}
        self._movement_destinations: dict[str, Position] = {}
        self._blocked_since: dict[str, float] = {}
        self._reroute_counts: dict[str, int] = {}
        self._cell_occupancy: dict[Position, str] = {}
        self._station_serving: dict[str, Task | None] = {}
        self._station_reserved: dict[str, Task | None] = {}
        self._station_service_end: dict[str, float | None] = {}
        self._station_waiting: dict[str, deque[Task]] = {}
        self.movement_events: list[MovementEvent] = []
        self.initial_robot_positions: dict[str, Position] = {
            robot.robot_id: robot.position for robot in warehouse.robots
        }
        self._robots_by_id: dict[str, Robot] = {
            robot.robot_id: robot for robot in warehouse.robots
        }
        self._stations_by_id: dict[str, Station] = {
            station.station_id: station for station in warehouse.stations
        }
        self._stations_by_position: dict[Position, Station] = {
            station.position: station for station in warehouse.stations
        }
        self._shelves_by_id: dict[str, Shelf] = {}
        for shelf in warehouse.shelves:
            resolved_shelf_id = shelf.shelf_id or f"shelf-{shelf.row}-{shelf.column}"
            self._shelves_by_id[resolved_shelf_id] = shelf

        for station in warehouse.stations:
            if station.station_type is not StationType.PICKING:
                continue
            self._station_serving[station.station_id] = None
            self._station_reserved[station.station_id] = None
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

        try:
            return self._robots_by_id[robot_id]
        except KeyError as error:
            raise ValueError(f"robot not found: {robot_id}") from error

    def _get_shelf_by_id(self, shelf_id: str) -> Shelf:
        """Return the warehouse shelf with the given identifier."""

        try:
            return self._shelves_by_id[shelf_id]
        except KeyError as error:
            raise ValueError(f"shelf not found: {shelf_id}") from error

    def _get_station_by_id(self, station_id: str) -> Station:
        """Return the warehouse station with the given identifier."""

        try:
            return self._stations_by_id[station_id]
        except KeyError as error:
            raise ValueError(f"station not found: {station_id}") from error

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

    def _move_robot_to(self, robot: Robot, position: Position) -> None:
        """Place a robot on a cell and update cell occupancy."""

        self._release_cell(robot.position, robot.robot_id)
        robot.update_position(position[0], position[1])
        self._cell_occupancy[robot.position] = robot.robot_id

    def _release_cell(self, position: Position, robot_id: str) -> None:
        """Release a cell only when it is still owned by the given robot."""

        if self._cell_occupancy.get(position) == robot_id:
            del self._cell_occupancy[position]

    def _cell_is_available(self, position: Position, task_id: str) -> bool:
        """Return whether a robot on ``task_id`` may enter a cell now."""

        return position not in self._cell_occupancy

    def _is_moving(self, task_id: str) -> bool:
        """Return whether the task currently has an active movement plan."""

        return task_id in self._task_paths

    def _begin_movement(
        self,
        task: Task,
        robot: Robot,
        destination: Position,
        via_cell: Position | None = None,
    ) -> bool:
        """Plan a route and start moving one cell per simulated second.

        ``via_cell`` adds an intermediate waypoint, used to make robots leave a
        station through its designed exit cell. Returns ``False`` when no route
        exists. Station cells other than the destination are treated as
        temporary obstacles so robots do not cut through a service point.
        """

        station_cells = {
            station.position for station in self.warehouse.stations
        }
        blocked_cells = frozenset(station_cells - {destination})

        if via_cell is not None and via_cell != robot.position:
            to_via = self.path_finder.find_path(
                robot.position,
                via_cell,
                blocked_cells=frozenset(station_cells),
            )
            if not to_via.found:
                return False
            from_via = self.path_finder.find_path(
                via_cell,
                destination,
                blocked_cells=blocked_cells,
            )
            if not from_via.found:
                return False
            path = to_via.path + from_via.path[1:]
        else:
            path_result = self.path_finder.find_path(
                robot.position,
                destination,
                blocked_cells=blocked_cells,
            )
            if not path_result.found:
                return False
            path = path_result.path

        self.event_scheduler.cancel(task.task_id)
        task_id = task.task_id
        self._task_paths[task_id] = path
        self._task_path_index[task_id] = 0
        self._movement_destinations[task_id] = destination
        self._blocked_since.pop(task_id, None)
        robot.set_status(RobotStatus.MOVING)

        if len(path) <= 1:
            shelf = self._get_shelf_by_id(task.shelf_id)
            station = (
                self._get_station_by_id(task.station_id)
                if task.station_id is not None
                else None
            )
            self._finish_movement(task, robot, shelf, station)
            return True

        self._schedule_task(task, 1.0)
        return True

    def _continue_movement(
        self,
        task: Task,
        robot: Robot,
        shelf: Shelf,
        station: Station | None,
    ) -> None:
        """Advance a moving robot by one cell, or wait for the next cell."""

        path = self._task_paths.get(task.task_id)
        if path is None:
            self._finish_movement(task, robot, shelf, station)
            return

        index = self._task_path_index.get(task.task_id, 0)
        if index + 1 >= len(path):
            self._finish_movement(task, robot, shelf, station)
            return

        next_cell = path[index + 1]
        if not self._cell_is_available(next_cell, task.task_id):
            next_station = self._stations_by_position.get(next_cell)
            if (
                next_station is not None
                and task.phase is TaskPhase.MOVING_TO_STATION
            ):
                self._queue_on_approach(task, robot, shelf, next_station)
                return
            self._wait_for_cell(task, robot, next_cell)
            return

        previous = robot.position
        self._release_cell(previous, robot.robot_id)
        robot.update_position(next_cell[0], next_cell[1])
        self._cell_occupancy[next_cell] = robot.robot_id
        self._task_path_index[task.task_id] = index + 1
        self.statistics.record_distance(robot.robot_id, 1.0)
        self.movement_events.append(
            MovementEvent(
                robot_id=robot.robot_id,
                from_position=previous,
                to_position=next_cell,
                simulation_time=self.simulation_time,
                task_id=task.task_id,
                carried_shelf_id=(
                    task.shelf_id if task.shelf_is_carried else None
                ),
            )
        )
        self._blocked_since.pop(task.task_id, None)

        departed_station = self._stations_by_position.get(previous)
        if departed_station is not None:
            self._advance_station_queue(departed_station)

        if index + 1 >= len(path) - 1:
            self._finish_movement(task, robot, shelf, station)
            return

        self._schedule_task(task, 1.0)

    def _queue_on_approach(
        self,
        task: Task,
        robot: Robot,
        shelf: Shelf,
        station: Station,
    ) -> None:
        """Stop at a busy station and join its queue instead of waiting.

        The station cell is claimed on arrival, so a robot may find a station
        that was free when it started travelling now occupied. In that case it
        queues in the adjacent cell it already occupies. If that cell is the
        station exit, the robot first moves to a real queue cell so departures
        are not blocked.
        """

        task_id = task.task_id
        self._task_paths.pop(task_id, None)
        self._task_path_index.pop(task_id, None)
        self._movement_destinations.pop(task_id, None)
        self._blocked_since.pop(task_id, None)

        if robot.position == self._station_exit_cell(station):
            cell = self._assign_queue_cell(station)
            if cell is not None:
                if self._begin_movement(task, robot, cell):
                    return

        self._handle_station_arrival(task, robot, shelf, station)

    def _finish_movement(
        self,
        task: Task,
        robot: Robot,
        shelf: Shelf,
        station: Station | None,
    ) -> None:
        """Complete a movement leg and run the matching phase transition."""

        task_id = task.task_id
        self._task_paths.pop(task_id, None)
        self._task_path_index.pop(task_id, None)
        self._reroute_counts.pop(task_id, None)
        self._blocked_since.pop(task_id, None)
        self._movement_destinations.pop(task_id, None)

        if task.phase is TaskPhase.MOVING_TO_SHELF:
            robot.set_status(RobotStatus.IDLE)
            self._record_event("shelf_reached")
            self._transition_task(task)
            self._schedule_task(task, self.lift_duration)
            return

        if task.phase is TaskPhase.MOVING_TO_STATION:
            robot.set_status(RobotStatus.IDLE)
            if station is None:
                raise ValueError("station is required to finish station movement")
            self._handle_station_arrival(task, robot, shelf, station)
            return

        if task.phase is TaskPhase.AT_PICKING_STATION:
            if station is None:
                raise ValueError("station is required to enter a station")
            robot.set_status(RobotStatus.WAITING)
            if self._station_reserved.get(station.station_id) is task:
                self._station_reserved[station.station_id] = None
            self._start_service(task, robot, shelf, station)
            return

        if task.phase is TaskPhase.RETURNING_SHELF:
            robot.set_status(RobotStatus.IDLE)
            if task.original_shelf_position is None:
                raise ValueError("task must have an original shelf position")
            shelf.row, shelf.column = task.original_shelf_position
            self.path_finder.set_shelf_carried(shelf, False)
            self._transition_task(task)
            self._schedule_task(task, self.lift_duration)
            return

        raise ValueError(f"movement ended in unsupported phase: {task.phase}")

    def _wait_for_cell(
        self,
        task: Task,
        robot: Robot,
        blocked_cell: Position,
    ) -> None:
        """Wait one second for a cell, rerouting after the deadlock timeout."""

        blocked_since = self._blocked_since.setdefault(
            task.task_id,
            self.simulation_time,
        )
        if self.simulation_time - blocked_since >= self.deadlock_timeout:
            rescheduled = self._resolve_deadlock(task, robot, blocked_cell)
            self._blocked_since[task.task_id] = self.simulation_time
            if not rescheduled:
                self._schedule_task(task, 1.0)
            return

        self._schedule_task(task, 1.0)

    def _resolve_deadlock(
        self,
        task: Task,
        robot: Robot,
        blocked_cell: Position,
    ) -> bool:
        """Reroute the lower-priority robot, or raise a clear deadlock error.

        Returns ``True`` when the blocked robot already has its next event
        scheduled (because it was the robot that rerouted), and ``False`` when
        the caller must reschedule it after another robot moved out of the way.

        The lower-priority robot is the one with the higher ``robot_id``.
        """

        blocker_id = self._cell_occupancy.get(blocked_cell)
        blocker_robot = (
            self._robots_by_id.get(blocker_id) if blocker_id is not None else None
        )
        blocker_task = (
            self._active_robot_assignments.get(blocker_id)
            if blocker_id is not None
            else None
        )

        if blocker_robot is None or blocker_id is None:
            if self._try_reroute(task, robot, frozenset({blocked_cell})):
                return True
            raise RuntimeError(
                f"deadlock at {blocked_cell}: {robot.robot_id} is blocked "
                f"by an immovable obstacle"
            )

        if blocker_id > robot.robot_id:
            yielding_task, yielding_robot = blocker_task, blocker_robot
            avoid = frozenset({robot.position})
        else:
            yielding_task, yielding_robot = task, robot
            avoid = frozenset({blocked_cell})

        if (
            yielding_task is not None
            and yielding_task.task_id in self._task_paths
        ):
            if self._try_reroute(yielding_task, yielding_robot, avoid):
                return yielding_task is task

        if (
            yielding_task is not task
            and self._try_reroute(task, robot, frozenset({blocked_cell}))
        ):
            return True

        raise RuntimeError(
            f"deadlock at {blocked_cell} between {robot.robot_id} "
            f"and {blocker_id}"
        )

    def _try_reroute(
        self,
        task: Task,
        robot: Robot,
        blocked_cells: frozenset[Position],
    ) -> bool:
        """Replan a moving robot around temporary obstacles."""

        destination = self._movement_destinations.get(task.task_id)
        if destination is None:
            return False

        reroute_count = self._reroute_counts.get(task.task_id, 0) + 1
        if reroute_count > 25:
            return False

        station_cells = {
            station.position for station in self.warehouse.stations
        }
        all_blocked = frozenset(
            set(blocked_cells) | (station_cells - {destination})
        )
        path_result = self.path_finder.find_path(
            robot.position,
            destination,
            blocked_cells=all_blocked,
        )
        if not path_result.found:
            return False

        self.event_scheduler.cancel(task.task_id)
        self._reroute_counts[task.task_id] = reroute_count
        self._task_paths[task.task_id] = path_result.path
        self._task_path_index[task.task_id] = 0
        self._blocked_since.pop(task.task_id, None)

        if len(path_result.path) <= 1:
            shelf = self._get_shelf_by_id(task.shelf_id)
            station = (
                self._get_station_by_id(task.station_id)
                if task.station_id is not None
                else None
            )
            self._finish_movement(task, robot, shelf, station)
            return True

        self._schedule_task(task, 1.0)
        return True

    def _release_task_reservations(self, task: Task) -> None:
        """Drop station reservations held by a finished task."""

        for station_id, reserved_task in self._station_reserved.items():
            if reserved_task is task:
                self._station_reserved[station_id] = None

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
        """Return whether a station has no service, reservation, or queue."""

        return (
            self._station_serving.get(station_id) is None
            and self._station_reserved.get(station_id) is None
            and not self._station_waiting.get(station_id)
        )

    def _station_estimate(self, station_id: str, travel: int) -> float:
        """Estimate the total time to reach, wait for, and use a station."""

        reservation_wait = 0.0
        if (
            self._station_serving.get(station_id) is None
            and self._station_reserved.get(station_id) is not None
        ):
            reservation_wait = self.service_duration

        return (
            travel
            + self._remaining_service_time(station_id)
            + reservation_wait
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
        """Return the first physically free queue cell for a station."""

        station_cells = {item.position for item in self.warehouse.stations}
        for cell in self._station_queue_cells(station):
            if cell in station_cells:
                continue
            if cell in self._cell_occupancy:
                continue
            return cell
        return None

    def _plan_station_destination(
        self,
        task: Task,
        station: Station,
    ) -> Position | None:
        """Return the cell to travel to after picking a shelf.

        Robots always head for the station itself. The station cell and the
        queue cells around it are claimed only on physical arrival, so a
        distant robot never reserves a cell that an earlier arrival needs.
        """

        return station.position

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
        if self._station_reserved.get(station_id) is task:
            self._station_reserved[station_id] = None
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
        """Start service, enter the station, or join the queue after arriving."""

        self._record_event("station_reached")
        station_id = station.station_id
        task.phase = TaskPhase.AT_PICKING_STATION

        if robot.position == station.position:
            if self._station_reserved.get(station_id) is task:
                self._station_reserved[station_id] = None
            self._start_service(task, robot, shelf, station)
            return

        if self._station_is_free(station_id):
            self._station_reserved[station_id] = task
            if not self._begin_movement(task, robot, station.position):
                self._station_reserved[station_id] = None
                raise RuntimeError(
                    f"no path from queue to station {station_id}"
                )
            return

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
        if self._is_moving(task.task_id):
            return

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
                self._switch_station(task, robot, target)
                return

        self._schedule_task(task, self.service_duration)

    def _switch_station(
        self,
        task: Task,
        robot: Robot,
        target: Station,
    ) -> None:
        """Leave the current queue and move to a better free station."""

        current_id = task.station_id
        if current_id is None:
            raise ValueError("queued task must have a station_id")

        self._station_waiting[current_id].remove(task)
        self._record_queue_wait_segment(task, current_id)
        task.station_id = target.station_id
        task.phase = TaskPhase.MOVING_TO_STATION
        self._record_event("station_switched")
        if not self._begin_movement(task, robot, target.position):
            raise RuntimeError(
                f"no path from queue to station {target.station_id}"
            )

    def _advance_station_queue(self, station: Station) -> None:
        """Move the next waiting robot into the now-free station cell."""

        station_id = station.station_id
        if self._station_serving.get(station_id) is not None:
            return
        if self._station_reserved.get(station_id) is not None:
            return
        if station.position in self._cell_occupancy:
            return

        waiting = self._station_waiting.get(station_id)
        if not waiting:
            return

        next_task = waiting.popleft()
        if next_task.robot_id is None:
            raise ValueError("queued task must have a robot_id")
        next_robot = self._get_robot_by_id(next_task.robot_id)
        self._station_reserved[station_id] = next_task
        next_task.phase = TaskPhase.AT_PICKING_STATION
        if not self._begin_movement(next_task, next_robot, station.position):
            self._station_reserved[station_id] = None
            raise RuntimeError(
                f"no path from queue to station {station_id}"
            )

    def _transition_task(self, task: Task) -> None:
        """Advance a task through its next valid lifecycle phase."""

        next_phase = self.task_transition_service.next_phase(task.phase)
        if next_phase is None:
            raise ValueError(f"task has no next phase from {task.phase}")
        task.phase = next_phase

    def _schedule_task(self, task: Task, delay: float = 0.0) -> None:
        """Schedule the next lifecycle event for a task."""

        task.event_generation += 1
        self.event_scheduler.schedule(
            ScheduledTask(
                task=task,
                next_event_time=self.simulation_time + delay,
                expected_phase=task.phase,
                generation=task.event_generation,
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
                if scheduled_task.generation != event_task.event_generation:
                    continue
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
            self._transition_task(task)
            if not self._begin_movement(task, robot, shelf.position):
                self._fail_task(task, "no path from robot to shelf")
                return
            return

        if task.phase is TaskPhase.MOVING_TO_SHELF:
            self._continue_movement(task, robot, shelf, station)
            return

        if task.phase is TaskPhase.SHELF_PICKED:
            task.shelf_is_carried = True
            self.path_finder.set_shelf_carried(shelf, True)
            self._record_event("shelf_picked")
            destination = self._plan_station_destination(task, station)
            if destination is None:
                self._fail_task(
                    task,
                    f"no queue cell available at station {station.station_id}",
                )
                return

            self._transition_task(task)
            if not self._begin_movement(task, robot, destination):
                self._release_task_reservations(task)
                self._fail_task(task, "no path from robot to station")
                return
            return

        if task.phase is TaskPhase.MOVING_TO_STATION:
            self._continue_movement(task, robot, shelf, station)
            return

        if task.phase is TaskPhase.AT_PICKING_STATION:
            if self._is_moving(task.task_id):
                self._continue_movement(task, robot, shelf, station)
            else:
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
            self._transition_task(task)
            if not self._begin_movement(
                task,
                robot,
                task.original_shelf_position,
                via_cell=self._station_exit_cell(station),
            ):
                self._release_task_reservations(task)
                self._fail_task(task, "no path from station to original shelf position")
                return
            return

        if task.phase is TaskPhase.RETURNING_SHELF:
            self._continue_movement(task, robot, shelf, station)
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

        self.event_scheduler.cancel(task.task_id)
        self._release_task_reservations(task)
        self._task_paths.pop(task.task_id, None)
        self._task_path_index.pop(task.task_id, None)
        self._movement_destinations.pop(task.task_id, None)
        self._blocked_since.pop(task.task_id, None)
        for waiting in self._station_waiting.values():
            if task in waiting:
                waiting.remove(task)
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
                if scheduled_task.generation != task.event_generation:
                    continue
                if (
                    scheduled_task.expected_phase is not None
                    and task.phase is not scheduled_task.expected_phase
                ):
                    continue

                self._execute_scheduled_phase(task)

                if task.phase is TaskPhase.COMPLETED:
                    self._remove_active_task(task.task_id)
                    self._release_task_reservations(task)
                    if task.robot_id is not None:
                        self._release_robot(task.robot_id)
                    self._release_shelf(task.shelf_id)
                    completed_tasks.append(task)
                elif task.phase is TaskPhase.FAILED:
                    self._remove_active_task(task.task_id)
                    self._release_task_reservations(task)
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
