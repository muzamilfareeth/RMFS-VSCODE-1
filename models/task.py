"""Domain model for one RMFS shelf fulfillment task."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TypeAlias


Position: TypeAlias = tuple[int, int]


class TaskPhase(str, Enum):
    """Lifecycle phases for one RMFS shelf fulfillment task."""

    CREATED = "created"
    ROBOT_ASSIGNED = "robot_assigned"
    MOVING_TO_SHELF = "moving_to_shelf"
    SHELF_PICKED = "shelf_picked"
    MOVING_TO_STATION = "moving_to_station"
    AT_PICKING_STATION = "at_picking_station"
    SERVICING = "servicing"
    RETURNING_SHELF = "returning_shelf"
    SHELF_RETURNED = "shelf_returned"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(slots=True)
class Task:
    """Represent one executable RMFS shelf fulfillment mission.

    A task connects an order request with the robot, shelf, and picking
    station involved in its execution. Its identity fields remain stable while
    its execution fields change as the simulation progresses. It stores mission
    state only; route calculation, entity movement, event recording, learning,
    and visualization belong to other layers.

    Args:
        task_id: Unique identifier for the task.
        order_id: Identifier of the order being fulfilled.
        robot_id: Identifier of the assigned robot, if one is assigned.
        shelf_id: Identifier of the shelf being fulfilled.
        station_id: Identifier of the selected picking station, if selected.
        phase: Current lifecycle phase of the task.
        original_shelf_position: Shelf position before transport, if known.
        shelf_is_carried: Whether the shelf is currently being carried.
        service_duration: Required picking service duration in simulation time.
        failure_reason: Explanation for a failed task, if applicable.
        queue_wait_started_at: When the task first found its station busy, if
            it has waited at all.
        queue_wait_time: Accumulated time spent waiting in station queues.
    """

    task_id: str
    order_id: str
    robot_id: str | None
    shelf_id: str
    station_id: str | None
    phase: TaskPhase
    original_shelf_position: Position | None
    shelf_is_carried: bool
    service_duration: float
    failure_reason: str | None
    line_id: str | None
    started_at: float | None = None
    service_started_at: float | None = None
    service_completed_at: float | None = None
    completed_at: float | None = None
    failed_at: float | None = None
    queue_wait_started_at: float | None = None
    queue_wait_time: float = 0.0
    event_generation: int = 0
