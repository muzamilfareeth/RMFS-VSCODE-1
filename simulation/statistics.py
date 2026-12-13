"""Simulation-only metrics and statistics for the RMFS project."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class RobotStatistics:
    """Store accumulated metrics for one robot."""

    robot_id: str
    total_distance_travelled: float = 0.0
    tasks_completed: int = 0
    total_service_time: float = 0.0
    total_queue_wait_time: float = 0.0


@dataclass(slots=True)
class StationStatistics:
    """Store accumulated metrics for one picking station."""

    station_id: str
    total_queue_wait_time: float = 0.0
    total_service_time: float = 0.0


class SimulationStatistics:
    """Collect and calculate statistics without controlling the simulation."""

    def __init__(self) -> None:
        """Initialize empty per-robot and per-station collections."""

        self._robot_statistics: dict[str, RobotStatistics] = {}
        self._station_statistics: dict[str, StationStatistics] = {}

    def register_robot(self, robot_id: str) -> None:
        """Register a robot for statistics tracking."""

        if not robot_id:
            raise ValueError("robot_id must not be empty")
        if robot_id in self._robot_statistics:
            raise ValueError(f"robot already registered: {robot_id}")

        self._robot_statistics[robot_id] = RobotStatistics(robot_id=robot_id)

    def register_station(self, station_id: str) -> None:
        """Register a station for statistics tracking."""

        if not station_id:
            raise ValueError("station_id must not be empty")
        if station_id in self._station_statistics:
            raise ValueError(f"station already registered: {station_id}")

        self._station_statistics[station_id] = StationStatistics(
            station_id=station_id
        )

    def record_distance(self, robot_id: str, distance: float) -> None:
        """Add travelled distance to a registered robot."""

        if distance < 0:
            raise ValueError("distance must be greater than or equal to 0")

        statistics = self._get_robot_statistics(robot_id)
        statistics.total_distance_travelled += distance

    def record_task_completed(self, robot_id: str) -> None:
        """Increment the completed-task count for a registered robot."""

        statistics = self._get_robot_statistics(robot_id)
        statistics.tasks_completed += 1

    def record_service_time(self, robot_id: str, duration: float) -> None:
        """Add service duration to a registered robot."""

        if duration < 0:
            raise ValueError("duration must be greater than or equal to 0")

        statistics = self._get_robot_statistics(robot_id)
        statistics.total_service_time += duration

    def record_queue_wait(self, robot_id: str, duration: float) -> None:
        """Add station queue waiting time to a registered robot."""

        if duration < 0:
            raise ValueError("duration must be greater than or equal to 0")

        statistics = self._get_robot_statistics(robot_id)
        statistics.total_queue_wait_time += duration

    def record_station_queue_wait(self, station_id: str, duration: float) -> None:
        """Add station queue waiting time to a registered station."""

        if duration < 0:
            raise ValueError("duration must be greater than or equal to 0")

        statistics = self._get_station_statistics(station_id)
        statistics.total_queue_wait_time += duration

    def record_station_service(self, station_id: str, duration: float) -> None:
        """Add service occupancy time to a registered station."""

        if duration < 0:
            raise ValueError("duration must be greater than or equal to 0")

        statistics = self._get_station_statistics(station_id)
        statistics.total_service_time += duration

    def total_completed_tasks(self) -> int:
        """Return the total number of completed tasks across all robots."""

        return sum(
            statistics.tasks_completed
            for statistics in self._robot_statistics.values()
        )

    def total_distance(self) -> float:
        """Return the total travelled distance across all robots."""

        return sum(
            statistics.total_distance_travelled
            for statistics in self._robot_statistics.values()
        )

    def total_queue_wait(self) -> float:
        """Return the total station queue waiting time across all robots."""

        return sum(
            statistics.total_queue_wait_time
            for statistics in self._robot_statistics.values()
        )

    def throughput(self, simulation_time: float) -> float:
        """Return completed tasks per unit of simulation time."""

        if simulation_time <= 0:
            return 0.0

        return self.total_completed_tasks() / simulation_time

    def robot_statistics(self, robot_id: str) -> RobotStatistics:
        """Return statistics for a registered robot."""

        return self._get_robot_statistics(robot_id)

    def station_statistics(self, station_id: str) -> StationStatistics:
        """Return statistics for a registered station."""

        return self._get_station_statistics(station_id)

    def all_robot_statistics(self) -> tuple[RobotStatistics, ...]:
        """Return all robot statistics in registration order."""

        return tuple(self._robot_statistics.values())

    def all_station_statistics(self) -> tuple[StationStatistics, ...]:
        """Return all station statistics in registration order."""

        return tuple(self._station_statistics.values())

    def station_utilization(self, station_id: str, simulation_time: float) -> float:
        """Return the fraction of time a station spent serving a robot."""

        if simulation_time <= 0:
            return 0.0

        statistics = self._get_station_statistics(station_id)
        return min(1.0, statistics.total_service_time / simulation_time)

    def _get_robot_statistics(self, robot_id: str) -> RobotStatistics:
        """Return registered statistics or raise a clear lookup error."""

        try:
            return self._robot_statistics[robot_id]
        except KeyError as error:
            raise ValueError(f"robot not registered: {robot_id}") from error

    def _get_station_statistics(self, station_id: str) -> StationStatistics:
        """Return registered station statistics or raise a clear lookup error."""

        try:
            return self._station_statistics[station_id]
        except KeyError as error:
            raise ValueError(f"station not registered: {station_id}") from error
