"""Domain model for the RMFS warehouse container.

The warehouse is the central aggregate for the RMFS domain. It holds the
warehouse dimensions and the domain entities that belong to the layout:
shelves, robots, and stations. The module intentionally stays free of Excel
loading, path finding, and visualization concerns.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .robot import Robot
from .shelf import Shelf
from .station import Station


@dataclass(slots=True)
class Warehouse:
	"""Represent the in-memory RMFS warehouse state.

	Args:
		rows: Number of rows in the warehouse grid.
		columns: Number of columns in the warehouse grid.
		shelves: Shelves currently placed in the warehouse.
		robots: Robots currently operating in the warehouse.
		stations: Stations currently available in the warehouse.

	The warehouse acts as the main container for domain entities. It stores
	the grid size and the objects that occupy or service the grid.
	"""

	rows: int
	columns: int
	shelves: list[Shelf] = field(default_factory=list)
	robots: list[Robot] = field(default_factory=list)
	stations: list[Station] = field(default_factory=list)

	def __post_init__(self) -> None:
		"""Validate the warehouse dimensions."""

		if self.rows <= 0:
			raise ValueError("rows must be greater than 0")
		if self.columns <= 0:
			raise ValueError("columns must be greater than 0")

	def add_shelf(self, shelf: Shelf) -> None:
		"""Add a shelf to the warehouse."""

		self.shelves.append(shelf)

	def add_robot(self, robot: Robot) -> None:
		"""Add a robot to the warehouse."""

		self.robots.append(robot)

	def add_station(self, station: Station) -> None:
		"""Add a station to the warehouse."""

		self.stations.append(station)

	def total_shelves(self) -> int:
		"""Return the number of shelves stored in the warehouse."""

		return len(self.shelves)

	def total_robots(self) -> int:
		"""Return the number of robots stored in the warehouse."""

		return len(self.robots)

	def total_stations(self) -> int:
		"""Return the number of stations stored in the warehouse."""

		return len(self.stations)
