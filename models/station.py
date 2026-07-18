"""Domain model for a station in an RMFS warehouse.

Stations are fixed service points in the warehouse grid. They can serve
different roles such as picking, replenishment, idle staging, or charging.
This module keeps the station model independent from warehouse orchestration
and robot behavior so it remains a simple domain entity.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class StationType(str, Enum):
	"""Supported station roles in version 1 of the RMFS model."""

	PICKING = "picking"
	REPLENISHMENT = "replenishment"
	IDLE = "idle"
	CHARGING = "charging"


@dataclass(slots=True)
class Station:
	"""Represent a service station in the warehouse layout.

	Args:
		station_id: Unique identifier for the station.
		row: Zero-based row position of the station.
		column: Zero-based column position of the station.
		station_type: Functional role of the station in the warehouse.
	"""

	station_id: str
	row: int
	column: int
	station_type: StationType = StationType.PICKING

	def __post_init__(self) -> None:
		"""Validate the station identity and position."""

		if not self.station_id:
			raise ValueError("station_id must not be empty")
		if self.row < 0:
			raise ValueError("row must be greater than or equal to 0")
		if self.column < 0:
			raise ValueError("column must be greater than or equal to 0")

	@property
	def position(self) -> tuple[int, int]:
		"""Return the station position as a ``(row, column)`` tuple."""

		return self.row, self.column

	def set_type(self, station_type: StationType) -> None:
		"""Update the station role."""

		self.station_type = station_type
