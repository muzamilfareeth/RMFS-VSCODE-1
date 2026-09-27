"""Scheduling data for future RMFS task execution."""

from __future__ import annotations

from dataclasses import dataclass

from models.task import Task


@dataclass(slots=True)
class ScheduledTask:
    """Represent a task scheduled for a future simulation time."""

    task: Task
    next_event_time: float

    def __post_init__(self) -> None:
        """Validate the scheduled event time."""

        if self.next_event_time < 0:
            raise ValueError("next_event_time must be greater than or equal to 0")

    def is_ready(self, current_time: float) -> bool:
        """Return whether the scheduled task is ready to execute."""

        return current_time >= self.next_event_time
