"""Matplotlib-based visualization for the RMFS warehouse layout.

This module contains rendering logic only. It consumes an existing
``Warehouse`` instance and draws the grid plus supported entities using the
centralized color configuration.
"""

from __future__ import annotations

import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.patches import Patch, Rectangle

from dataclasses import dataclass

from models import StationType
from models.warehouse import Warehouse

from .colors import DEFAULT_ENTITY_COLOR, ENTITY_COLORS


@dataclass(slots=True)
class WarehouseVisualizer:
	"""Render an RMFS warehouse using matplotlib.

	Args:
		warehouse: Warehouse instance to visualize.
		title: Plot title shown above the grid.
	"""

	warehouse: Warehouse
	title: str = "RMFS Warehouse"

	def render(self) -> tuple[Figure, Axes]:
		"""Create the matplotlib figure and axes for the warehouse view."""

		figure, axes = plt.subplots(
			figsize=(max(8, self.warehouse.columns), max(8, self.warehouse.rows))
		)
		self.draw_layout(axes)
		self._draw_robots(axes)
		axes.set_title(self.title)
		figure.tight_layout()
		return figure, axes

	def draw_layout(self, axes: Axes) -> None:
		"""Draw the static warehouse layout without the robots.

		Animation code uses this to render shelves, stations, the grid, and
		the legend once, then overlays moving robots on top.
		"""

		self._configure_axes(axes)
		self._draw_grid(axes)
		self._draw_static_entities(axes)
		self._draw_legend(axes)

	def show(self) -> tuple[Figure, Axes]:
		"""Render the warehouse and display the figure."""

		figure, axes = self.render()
		plt.show()
		return figure, axes

	def _configure_axes(self, axes: Axes) -> None:
		"""Configure axes limits, ticks, and aspect ratio."""

		axes.set_xlim(0, self.warehouse.columns)
		axes.set_ylim(self.warehouse.rows, 0)
		axes.set_aspect("equal")
		axes.set_xticks(range(self.warehouse.columns + 1))
		axes.set_yticks(range(self.warehouse.rows + 1))
		axes.grid(True, which="both", color="#B0B0B0", linewidth=0.6)
		axes.set_xlabel("Column")
		axes.set_ylabel("Row")

	def _draw_grid(self, axes: Axes) -> None:
		"""Draw the warehouse boundary grid."""

		for row in range(self.warehouse.rows):
			for column in range(self.warehouse.columns):
				axes.add_patch(
					Rectangle(
						(column, row),
						1,
						1,
						facecolor=ENTITY_COLORS["empty"],
						edgecolor="#D9D9D9",
						linewidth=0.5,
					)
				)

	def _draw_entities(self, axes: Axes) -> None:
		"""Draw shelves, stations, and robots on top of the grid."""

		self._draw_static_entities(axes)
		self._draw_robots(axes)

	def _draw_static_entities(self, axes: Axes) -> None:
		"""Draw shelves and stations on top of the grid."""

		for shelf in self.warehouse.shelves:
			color_key = "required_shelf" if shelf.is_required else "shelf"
			axes.add_patch(
				Rectangle(
					(shelf.column, shelf.row),
					1,
					1,
					facecolor=ENTITY_COLORS[color_key],
					edgecolor="#404040",
					linewidth=1.0,
				)
			)

		for station in self.warehouse.stations:
			color_key = self._station_color_key(station.station_type)
			axes.add_patch(
				Rectangle(
					(station.column + 0.1, station.row + 0.1),
					0.8,
					0.8,
					facecolor=ENTITY_COLORS[color_key],
					edgecolor="#1F1F1F",
					linewidth=1.0,
					hatch="//",
				)
			)

	def _draw_robots(self, axes: Axes) -> None:
		"""Draw the robots at their current warehouse positions."""

		for robot in self.warehouse.robots:
			axes.scatter(
				robot.column + 0.5,
				robot.row + 0.5,
				s=220,
				c=ENTITY_COLORS["robot"],
				marker="o",
				edgecolors="#1F1F1F",
				linewidths=1.0,
				zorder=5,
			)
			axes.text(
				robot.column + 0.5,
				robot.row + 0.5,
				robot.robot_id,
				ha="center",
				va="center",
				fontsize=8,
				color="#FFFFFF",
				zorder=6,
			)

	def _draw_legend(self, axes: Axes) -> None:
		"""Add a legend for the supported RMFS entities."""

		legend_items = [
			Patch(facecolor=ENTITY_COLORS["shelf"], edgecolor="#404040", label="Shelf"),
			Patch(
				facecolor=ENTITY_COLORS["required_shelf"],
				edgecolor="#404040",
				label="Required Shelf",
			),
			Patch(
				facecolor=ENTITY_COLORS["picking_station"],
				edgecolor="#1F1F1F",
				hatch="//",
				label="Picking Station",
			),
			Patch(
				facecolor=ENTITY_COLORS["replenishment_station"],
				edgecolor="#1F1F1F",
				hatch="//",
				label="Replenishment Station",
			),
			Patch(
				facecolor=ENTITY_COLORS["idle_station"],
				edgecolor="#1F1F1F",
				hatch="//",
				label="Idle Station",
			),
			Patch(
				facecolor=ENTITY_COLORS["charging_station"],
				edgecolor="#1F1F1F",
				hatch="//",
				label="Charging Station",
			),
			Patch(facecolor=ENTITY_COLORS["robot"], edgecolor="#1F1F1F", label="Robot"),
		]
		axes.legend(handles=legend_items, loc="upper right", frameon=True)

	def _station_color_key(self, station_type: StationType) -> str:
		"""Map a station type to the shared color configuration key."""

		if station_type is StationType.PICKING:
			return "picking_station"
		if station_type is StationType.REPLENISHMENT:
			return "replenishment_station"
		if station_type is StationType.IDLE:
			return "idle_station"
		if station_type is StationType.CHARGING:
			return "charging_station"
		return DEFAULT_ENTITY_COLOR
