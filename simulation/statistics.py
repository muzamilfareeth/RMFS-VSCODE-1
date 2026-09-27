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


class SimulationStatistics:
    """Collect and calculate statistics without controlling the simulation."""

    def __init__(self) -> None:
        """Initialize an empty per-robot statistics collection."""

        self._robot_statistics: dict[str, RobotStatistics] = {}

    def register_robot(self, robot_id: str) -> None:
        """Register a robot for statistics tracking."""

        if not robot_id:
            raise ValueError("robot_id must not be empty")
        if robot_id in self._robot_statistics:
            raise ValueError(f"robot already registered: {robot_id}")

        self._robot_statistics[robot_id] = RobotStatistics(robot_id=robot_id)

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

    def throughput(self, simulation_time: float) -> float:
        """Return completed tasks per unit of simulation time."""

        if simulation_time <= 0:
            return 0.0

        return self.total_completed_tasks() / simulation_time

    def robot_statistics(self, robot_id: str) -> RobotStatistics:
        """Return statistics for a registered robot."""

        return self._get_robot_statistics(robot_id)

    def all_robot_statistics(self) -> tuple[RobotStatistics, ...]:
        """Return all robot statistics in registration order."""

        return tuple(self._robot_statistics.values())

    def _get_robot_statistics(self, robot_id: str) -> RobotStatistics:
        """Return registered statistics or raise a clear lookup error."""

        try:
            return self._robot_statistics[robot_id]
        except KeyError as error:
            raise ValueError(f"robot not registered: {robot_id}") from error
