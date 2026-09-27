"""Task lifecycle transition rules for the RMFS simulation."""

from __future__ import annotations

from models.task import TaskPhase


class TaskTransitionService:
    """Determine the next valid phase in an RMFS task lifecycle."""

    _NEXT_PHASES: dict[TaskPhase, TaskPhase] = {
        TaskPhase.CREATED: TaskPhase.ROBOT_ASSIGNED,
        TaskPhase.ROBOT_ASSIGNED: TaskPhase.MOVING_TO_SHELF,
        TaskPhase.MOVING_TO_SHELF: TaskPhase.SHELF_PICKED,
        TaskPhase.SHELF_PICKED: TaskPhase.MOVING_TO_STATION,
        TaskPhase.MOVING_TO_STATION: TaskPhase.AT_PICKING_STATION,
        TaskPhase.AT_PICKING_STATION: TaskPhase.SERVICING,
        TaskPhase.SERVICING: TaskPhase.RETURNING_SHELF,
        TaskPhase.RETURNING_SHELF: TaskPhase.SHELF_RETURNED,
        TaskPhase.SHELF_RETURNED: TaskPhase.COMPLETED,
    }

    def next_phase(self, current_phase: TaskPhase) -> TaskPhase | None:
        """Return the next lifecycle phase for ``current_phase``.

        ``COMPLETED`` and ``FAILED`` are terminal phases and return ``None``.
        This method does not modify a Task or any simulation state.
        """

        return self._NEXT_PHASES.get(current_phase)
