"""Read-only simulation reporting for the RMFS project."""

from __future__ import annotations

from dataclasses import dataclass

from .statistics import SimulationStatistics


@dataclass(frozen=True, slots=True)
class RobotReport:
    """Represent a read-only report snapshot for one robot."""

    robot_id: str
    total_distance_travelled: float
    tasks_completed: int
    total_service_time: float
    total_queue_wait_time: float


@dataclass(frozen=True, slots=True)
class StationReport:
    """Represent a read-only report snapshot for one station."""

    station_id: str
    total_queue_wait_time: float
    total_service_time: float
    utilization: float


class SimulationReport:
    """Provide read-only summaries from simulation statistics."""

    def __init__(
        self,
        statistics: SimulationStatistics,
        simulation_time: float,
    ) -> None:
        """Initialize a report backed by existing statistics."""

        self.statistics: SimulationStatistics = statistics
        self.simulation_time: float = simulation_time

    def total_tasks_completed(self) -> int:
        """Return the total number of completed tasks."""

        return self.statistics.total_completed_tasks()

    def total_distance(self) -> float:
        """Return the total distance travelled by all robots."""

        return self.statistics.total_distance()

    def total_queue_wait(self) -> float:
        """Return the total station queue waiting time."""

        return self.statistics.total_queue_wait()

    def throughput(self) -> float:
        """Return completed tasks per unit of simulation time."""

        return self.statistics.throughput(self.simulation_time)

    def robot_reports(self) -> tuple[RobotReport, ...]:
        """Return report snapshots for all registered robots."""

        return tuple(
            RobotReport(
                robot_id=statistics.robot_id,
                total_distance_travelled=statistics.total_distance_travelled,
                tasks_completed=statistics.tasks_completed,
                total_service_time=statistics.total_service_time,
                total_queue_wait_time=statistics.total_queue_wait_time,
            )
            for statistics in self.statistics.all_robot_statistics()
        )

    def station_reports(self) -> tuple[StationReport, ...]:
        """Return report snapshots for all registered stations."""

        return tuple(
            StationReport(
                station_id=statistics.station_id,
                total_queue_wait_time=statistics.total_queue_wait_time,
                total_service_time=statistics.total_service_time,
                utilization=self.statistics.station_utilization(
                    statistics.station_id,
                    self.simulation_time,
                ),
            )
            for statistics in self.statistics.all_station_statistics()
        )

    def print_report(self) -> None:
        """Print a readable report of the simulation results."""

        print("===== RMFS Simulation Report =====")
        print()
        print(f"Simulation Time: {self.simulation_time}")
        print()
        print(f"Total Tasks Completed: {self.total_tasks_completed()}")
        print()
        print(f"Total Distance Travelled: {self.total_distance()}")
        print()
        print(f"Total Queue Wait Time: {self.total_queue_wait()}")
        print()
        print(f"Throughput: {self.throughput():.4f} tasks/sec")
        print()
        print("----- Robot Statistics -----")
        print()

        for report in self.robot_reports():
            print(f"Robot: {report.robot_id}")
            print(f"Distance Travelled: {report.total_distance_travelled}")
            print(f"Tasks Completed: {report.tasks_completed}")
            print(f"Service Time: {report.total_service_time}")
            print(f"Queue Wait Time: {report.total_queue_wait_time}")
            print()

        print("----- Station Statistics -----")
        print()

        for report in self.station_reports():
            print(f"Station: {report.station_id}")
            print(f"Queue Wait Time: {report.total_queue_wait_time}")
            print(f"Service Time: {report.total_service_time}")
            print(f"Utilization: {report.utilization:.4f}")
            print()
