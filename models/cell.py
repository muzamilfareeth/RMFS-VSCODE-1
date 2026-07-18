"""Domain model for a single warehouse grid cell.

This module defines the base building block used by the RMFS warehouse
layout. A cell stores its grid coordinates, the raw value loaded from the
layout source, and a normalized cell type that can be used consistently by
the rest of the domain layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class CellType(str, Enum):
	"""Normalized categories for values loaded from the warehouse layout."""

	EMPTY = "empty"
	SHELF = "shelf"
	REQUIRED_SHELF = "required_shelf"
	PICKING_STATION = "picking_station"
	REPLENISHMENT_STATION = "replenishment_station"
	IDLE_STATION = "idle_station"
	CHARGING_STATION = "charging_station"
	ROBOT_STARTING_POSITION = "robot_starting_position"


@dataclass(slots=True)
class Cell:
	"""Represent one location in the warehouse grid.

	Args:
		row: Zero-based row index in the warehouse grid.
		column: Zero-based column index in the warehouse grid.
		cell_type: Normalized category describing the semantic role of the cell.
		value: Optional raw value loaded from Excel or another layout source.
	"""

	row: int
	column: int
	cell_type: CellType = CellType.EMPTY
	value: int | None = None

	def __post_init__(self) -> None:
		"""Validate the cell coordinates and keep the model consistent."""

		if self.row < 0:
			raise ValueError("row must be greater than or equal to 0")
		if self.column < 0:
			raise ValueError("column must be greater than or equal to 0")

	@property
	def position(self) -> tuple[int, int]:
		"""Return the grid position as a ``(row, column)`` tuple."""

		return self.row, self.column

	@property
	def is_empty(self) -> bool:
		"""Return ``True`` when the cell represents empty space."""

		return self.cell_type is CellType.EMPTY

	def matches_type(self, cell_type: CellType) -> bool:
		"""Check whether the cell is assigned to the given type."""

		return self.cell_type is cell_type
