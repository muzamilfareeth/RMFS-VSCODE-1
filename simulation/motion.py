"""Per-cell movement records for RMFS robots.

The simulation moves robots one grid cell per simulated second. Every
successful step is recorded so the visualization layer can replay the run
instead of showing only the final state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias


Position: TypeAlias = tuple[int, int]


@dataclass(frozen=True, slots=True)
class MovementEvent:
    """Represent one successful one-cell robot movement.

    Args:
        robot_id: Identifier of the robot that moved.
        from_position: Cell the robot left.
        to_position: Cell the robot entered.
        simulation_time: Time at which the step completed.
        task_id: Task the robot was executing.
        carried_shelf_id: Shelf identifier carried during the step, if any.
    """

    robot_id: str
    from_position: Position
    to_position: Position
    simulation_time: float
    task_id: str
    carried_shelf_id: str | None
