"""Domain model for a robot in an RMFS warehouse.

Robots are the mobile agents that travel through the warehouse grid to
interact with shelves and stations. This module keeps the robot model
independent from path-finding, warehouse orchestration, and order logic so it
can remain a simple version-one domain entity.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class RobotStatus(str, Enum):
	"""Basic lifecycle states for a robot in version 1."""

	IDLE = "idle"
	MOVING = "moving"
	CHARGING = "charging"
	WAITING = "waiting"


@dataclass(slots=True)
class Robot:
	"""Represent a robot operating on the warehouse grid.

	Args:
		robot_id: Unique identifier for the robot.
		row: Zero-based row position of the robot.
		column: Zero-based column position of the robot.
		status: Current robot status in the warehouse.
	"""

	robot_id: str
	row: int
	column: int
	status: RobotStatus = RobotStatus.IDLE

	def __post_init__(self) -> None:
		"""Validate the robot position and keep the model consistent."""

		if not self.robot_id:
			raise ValueError("robot_id must not be empty")
		if self.row < 0:
			raise ValueError("row must be greater than or equal to 0")
		if self.column < 0:
			raise ValueError("column must be greater than or equal to 0")

	@property
	def position(self) -> tuple[int, int]:
		"""Return the robot position as a ``(row, column)`` tuple."""

		return self.row, self.column

	def update_position(self, row: int, column: int) -> None:
		"""Update the robot position without deciding how it moves."""

		if row < 0:
			raise ValueError("row must be greater than or equal to 0")
		if column < 0:
			raise ValueError("column must be greater than or equal to 0")

		self.row = row
		self.column = column

	def set_status(self, status: RobotStatus) -> None:
		"""Update the robot status."""

		self.status = status
