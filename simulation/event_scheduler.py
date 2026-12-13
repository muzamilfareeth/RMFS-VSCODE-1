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

    A task may only have one active event. Calling :meth:`schedule` again with
    the same task identifier is rejected until the event is popped or
    explicitly cancelled. Cancelling is used when an earlier event no longer
    applies, for example when a queued robot starts service before its next
    queue re-evaluation is due.
    """

    def __init__(self) -> None:
        """Initialize an empty event scheduler."""

        self._heap: list[tuple[float, int, ScheduledTask]] = []
        self._active_sequences: dict[str, int] = {}
        self._sequence: int = 0

    def schedule(self, task: ScheduledTask) -> None:
        """Add a scheduled task, rejecting duplicate task identifiers."""

        task_id = task.task.task_id
        if task_id in self._active_sequences:
            raise ValueError(f"task already scheduled: {task_id}")

        sequence = self._sequence
        self._sequence += 1
        heapq.heappush(self._heap, (task.next_event_time, sequence, task))
        self._active_sequences[task_id] = sequence

    def cancel(self, task_id: str) -> bool:
        """Cancel a pending event for ``task_id``, if one exists.

        Returns:
            ``True`` when a pending event was cancelled, ``False`` otherwise.
        """

        return self._active_sequences.pop(task_id, None) is not None

    def pending_count(self) -> int:
        """Return the number of scheduled tasks waiting to be processed."""

        return len(self._active_sequences)

    def next_event_time(self) -> float | None:
        """Return the earliest scheduled event time, if any."""

        self._discard_stale_entries()
        if not self._heap:
            return None

        return self._heap[0][0]

    def pop_ready_tasks(self, current_time: float) -> tuple[ScheduledTask, ...]:
        """Remove and return all tasks ready at ``current_time``.

        Ready tasks are returned in scheduled-time order and then in
        scheduling order, matching the deterministic behavior of the previous
        list-based implementation. Stale entries left behind by
        :meth:`cancel` are dropped.
        """

        ready_tasks: list[ScheduledTask] = []
        while self._heap and self._heap[0][0] <= current_time:
            _, sequence, scheduled_task = heapq.heappop(self._heap)
            task_id = scheduled_task.task.task_id
            if self._active_sequences.get(task_id) != sequence:
                continue

            del self._active_sequences[task_id]
            ready_tasks.append(scheduled_task)

        return tuple(ready_tasks)

    def advance_time(self) -> float | None:
        """Return the next scheduled event time without changing state."""

        return self.next_event_time()

    def _discard_stale_entries(self) -> None:
        """Drop heap entries whose events were cancelled or superseded."""

        while self._heap:
            _, sequence, scheduled_task = self._heap[0]
            task_id = scheduled_task.task.task_id
            if self._active_sequences.get(task_id) == sequence:
                break
            heapq.heappop(self._heap)
