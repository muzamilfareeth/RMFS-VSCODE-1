"""Discrete-event scheduling for RMFS tasks."""

from __future__ import annotations

from simulation.scheduled_task import ScheduledTask


class EventScheduler:
    """Manage future task events using a simple list-based scheduler."""

    def __init__(self) -> None:
        """Initialize an empty event scheduler."""

        self._scheduled_tasks: list[ScheduledTask] = []

    def schedule(self, task: ScheduledTask) -> None:
        """Add a scheduled task, rejecting duplicate task identifiers."""

        if any(
            scheduled_task.task.task_id == task.task.task_id
            for scheduled_task in self._scheduled_tasks
        ):
            raise ValueError(f"task already scheduled: {task.task.task_id}")

        self._scheduled_tasks.append(task)

    def pending_count(self) -> int:
        """Return the number of scheduled tasks waiting to be processed."""

        return len(self._scheduled_tasks)

    def next_event_time(self) -> float | None:
        """Return the earliest scheduled event time, if any."""

        if not self._scheduled_tasks:
            return None

        return min(task.next_event_time for task in self._scheduled_tasks)

    def pop_ready_tasks(self, current_time: float) -> tuple[ScheduledTask, ...]:
        """Remove and return all tasks ready at ``current_time``."""

        ready_tasks = tuple(
            task
            for task in self._scheduled_tasks
            if task.is_ready(current_time)
        )
        self._scheduled_tasks = [
            task
            for task in self._scheduled_tasks
            if not task.is_ready(current_time)
        ]
        return ready_tasks

    def advance_time(self) -> float | None:
        """Return the next scheduled event time without changing state."""

        return self.next_event_time()
