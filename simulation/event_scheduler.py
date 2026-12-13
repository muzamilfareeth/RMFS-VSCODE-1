"""Discrete-event scheduling for RMFS tasks."""

from __future__ import annotations

import heapq

from simulation.scheduled_task import ScheduledTask


class EventScheduler:
    """Manage future task events using a binary heap.

    Events are ordered by their scheduled time and, for equal times, by the
    order in which they were scheduled. The earlier list implementation kept
    the same ordering but scanned the whole list on every operation, which
    becomes expensive once per-cell movement produces many events per second.
    """

    def __init__(self) -> None:
        """Initialize an empty event scheduler."""

        self._heap: list[tuple[float, int, ScheduledTask]] = []
        self._scheduled_task_ids: set[str] = set()
        self._sequence: int = 0

    def schedule(self, task: ScheduledTask) -> None:
        """Add a scheduled task, rejecting duplicate task identifiers."""

        task_id = task.task.task_id
        if task_id in self._scheduled_task_ids:
            raise ValueError(f"task already scheduled: {task_id}")

        heapq.heappush(
            self._heap,
            (task.next_event_time, self._sequence, task),
        )
        self._sequence += 1
        self._scheduled_task_ids.add(task_id)

    def pending_count(self) -> int:
        """Return the number of scheduled tasks waiting to be processed."""

        return len(self._heap)

    def next_event_time(self) -> float | None:
        """Return the earliest scheduled event time, if any."""

        if not self._heap:
            return None

        return self._heap[0][0]

    def pop_ready_tasks(self, current_time: float) -> tuple[ScheduledTask, ...]:
        """Remove and return all tasks ready at ``current_time``.

        Ready tasks are returned in scheduled-time order and then in
        scheduling order, matching the deterministic behavior of the previous
        list-based implementation.
        """

        ready_tasks: list[ScheduledTask] = []
        while self._heap and self._heap[0][0] <= current_time:
            _, _, scheduled_task = heapq.heappop(self._heap)
            self._scheduled_task_ids.discard(scheduled_task.task.task_id)
            ready_tasks.append(scheduled_task)

        return tuple(ready_tasks)

    def advance_time(self) -> float | None:
        """Return the next scheduled event time without changing state."""

        return self.next_event_time()
