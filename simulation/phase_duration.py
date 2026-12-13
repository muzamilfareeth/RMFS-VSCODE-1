"""Simulation-time duration rules for RMFS task phases."""

from __future__ import annotations

from models.task import TaskPhase


class PhaseDurationService:
    """Determine elapsed simulation time for task phase transitions."""

    def duration_for_phase(
        self,
        phase: TaskPhase,
        *,
        movement_distance: int = 0,
        lift_duration: float = 3.0,
        service_duration: float = 15.0,
    ) -> float:
        """Return the simulation duration associated with a task phase.

        Movement phases use ``movement_distance`` as their duration. The
        shelf-pick phase uses ``lift_duration`` and the servicing phase uses
        ``service_duration``. All other phases have zero duration.

        Args:
            phase: Task phase whose duration should be calculated.
            movement_distance: Number of movement cells traversed.
            lift_duration: Time required to lift a shelf.
            service_duration: Time required to service a shelf at a station.

        Raises:
            ValueError: If any duration or distance is negative.
        """

        if movement_distance < 0:
            raise ValueError("movement_distance must be greater than or equal to 0")
        if lift_duration < 0:
            raise ValueError("lift_duration must be greater than or equal to 0")
        if service_duration < 0:
            raise ValueError("service_duration must be greater than or equal to 0")

        if phase in {
            TaskPhase.MOVING_TO_SHELF,
            TaskPhase.MOVING_TO_STATION,
            TaskPhase.RETURNING_SHELF,
        }:
            return float(movement_distance)
        if phase is TaskPhase.SHELF_PICKED:
            return lift_duration
        if phase is TaskPhase.SERVICING:
            return service_duration
        return 0.0
