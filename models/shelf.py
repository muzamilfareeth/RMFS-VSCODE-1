"""Domain model for a shelf in an RMFS warehouse.

Shelves are the storage locations that robots eventually visit to pick or
replenish goods. This module keeps the shelf model independent from the
warehouse, order, and robot layers so it can be reused as a simple domain
object.
"""

from __future__ import annotations

from dataclasses import dataclass

from .cell import Cell, CellType


@dataclass(slots=True)
class Shelf(Cell):
	"""Represent a storage location in the warehouse layout.

	Args:
		row: Zero-based row index of the shelf.
		column: Zero-based column index of the shelf.
		shelf_id: Optional application-level identifier for the shelf.
		is_required: Whether the shelf is required by the layout or demand.
		value: Optional raw numeric value loaded from the warehouse layout.

	A shelf is still located on the grid like any other cell, but it carries
	shelf-specific meaning that later warehouse and order logic can use.
	"""

	shelf_id: str | None = None
	is_required: bool = False

	def __post_init__(self) -> None:
		"""Validate the shelf and normalize its cell type."""

		self.cell_type = CellType.REQUIRED_SHELF if self.is_required else CellType.SHELF
		Cell.__post_init__(self)  # Call the base class validation

	@property
	def is_storage_location(self) -> bool:
		"""Return ``True`` because shelves always represent storage space."""

		return True

	def mark_required(self) -> None:
		"""Mark the shelf as required and update its normalized cell type."""

		self.is_required = True
		self.cell_type = CellType.REQUIRED_SHELF

