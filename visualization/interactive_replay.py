"""Interactive replay window with pause, step, seek and follow controls.

The replay is a recording, so every control is only a change of frame index.
No part of the simulation is re-run while stepping.
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Mapping, Sequence

import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.widgets import Slider

from models.warehouse import Warehouse
from simulation.motion import MovementEvent, Position

from .colors import ENTITY_COLORS
from .replay_controller import ReplayController
from .warehouse_visualizer import WarehouseVisualizer, figure_size


HIGHLIGHT_COLOR = "#00C853"
ARROW_COLOR = "#1F1F1F"
FOLLOW_RADIUS = 12
LARGE_REPLAY_FRAMES = 1000

HELP_TEXT = (
	"space play/pause   left/right 1 step   shift+left/right 10   "
	"ctrl+left/right 60   home/end jump   1-8 follow   0 full view   +/- speed"
)


@dataclass(slots=True)
class InteractiveReplay:
	"""Drive a matplotlib replay with keyboard and slider controls.

	Args:
		warehouse: Warehouse drawn behind the robots.
		frames: Robot positions for every replay frame.
		frame_times: Simulation time of every replay frame.
		movement_events: Recorded steps used to draw the move arrows.
		title: Plot title.
		interval_ms: Delay between playback ticks in milliseconds.
	"""

	warehouse: Warehouse
	frames: Sequence[Mapping[str, Position]]
	frame_times: Sequence[float]
	movement_events: Sequence[MovementEvent]
	title: str = "RMFS Replay"
	interval_ms: int = 200

	controller: ReplayController | None = field(default=None, init=False)
	figure: Figure | None = field(default=None, init=False)
	axes: Axes | None = field(default=None, init=False)
	animation: FuncAnimation | None = field(default=None, init=False)
	slider: Slider | None = field(default=None, init=False)
	info: object | None = field(default=None, init=False)
	scatters: dict[str, object] = field(default_factory=dict, init=False)
	labels: dict[str, object] = field(default_factory=dict, init=False)
	arrows: list[object] = field(default_factory=list, init=False)
	robot_ids: tuple[str, ...] = field(default=(), init=False)
	followed_robot: str | None = field(default=None, init=False)
	events_by_time: dict[float, tuple[MovementEvent, ...]] = field(
		default_factory=dict,
		init=False,
	)
	_syncing_slider: bool = field(default=False, init=False)

	def build(self) -> tuple[Figure, Axes, FuncAnimation]:
		"""Build the interactive figure and start a paused animation."""

		if len(self.frames) != len(self.frame_times):
			raise ValueError("frames and frame_times must have the same length")
		if not self.frames:
			raise ValueError("a replay needs at least one frame")

		self.events_by_time = self._group_events_by_time()
		self.robot_ids = tuple(sorted(self.frames[0]))
		self.controller = ReplayController(
			self.frame_times,
			speed=1 if len(self.frame_times) <= LARGE_REPLAY_FRAMES else 10,
		)

		figure, axes = plt.subplots(figsize=figure_size(self.warehouse))
		WarehouseVisualizer(self.warehouse, self.title).draw_layout(axes)
		figure.subplots_adjust(bottom=0.16)
		self.figure = figure
		self.axes = axes

		for robot_id in self.robot_ids:
			row, column = self.frames[0][robot_id]
			self.scatters[robot_id] = axes.scatter(
				column + 0.5,
				row + 0.5,
				s=220,
				c=ENTITY_COLORS["robot"],
				marker="o",
				edgecolors="#1F1F1F",
				linewidths=1.0,
				zorder=5,
			)
			self.labels[robot_id] = axes.text(
				column + 0.5,
				row + 0.5,
				robot_id,
				ha="center",
				va="center",
				fontsize=8,
				color="#FFFFFF",
				zorder=6,
			)

		self.info = axes.text(
			0.012,
			0.985,
			"",
			transform=axes.transAxes,
			ha="left",
			va="top",
			fontsize=9,
			family="monospace",
			zorder=10,
			bbox={
				"boxstyle": "round,pad=0.4",
				"facecolor": "#FFFFFF",
				"edgecolor": "#B0B0B0",
				"alpha": 0.88,
			},
		)

		start, end = self.frame_times[0], self.frame_times[-1]
		if end > start:
			slider_axes = figure.add_axes((0.15, 0.05, 0.7, 0.03))
			self.slider = Slider(
				slider_axes,
				"time (s)",
				start,
				end,
				valinit=start,
				valstep=1.0,
				valfmt="%0.0f",
			)
			self.slider.on_changed(self.on_slider)

		axes.text(
			0.5,
			-0.075,
			HELP_TEXT,
			transform=axes.transAxes,
			ha="center",
			va="top",
			fontsize=8,
			color="#404040",
		)

		def update(_frame: object) -> tuple[object, ...]:
			assert self.controller is not None
			if self.controller.playing:
				self.controller.advance_playback()
				return self.apply()
			return self.artists()

		self.apply()
		animation = FuncAnimation(
			figure,
			update,
			frames=itertools.count(),
			interval=max(1, self.interval_ms),
			repeat=False,
			blit=False,
			cache_frame_data=False,
		)
		figure.canvas.mpl_connect("key_press_event", self.on_key)
		figure.canvas.mpl_connect("close_event", self._on_close)
		self.animation = animation
		return figure, axes, animation

	def apply(self) -> tuple[object, ...]:
		"""Draw the frame selected by the controller."""

		assert self.controller is not None
		assert self.axes is not None
		index = self.controller.index
		simulation_time = self.frame_times[index]
		frame = self.frames[index]

		for robot_id in self.robot_ids:
			row, column = frame[robot_id]
			scatter = self.scatters[robot_id]
			scatter.set_offsets([(column + 0.5, row + 0.5)])
			scatter.set_facecolor(
				HIGHLIGHT_COLOR
				if robot_id == self.followed_robot
				else ENTITY_COLORS["robot"]
			)
			self.labels[robot_id].set_position((column + 0.5, row + 0.5))

		self._draw_arrows(simulation_time)
		self._apply_camera(frame)
		self.axes.set_title(
			f"{self.title} - t={simulation_time:.0f}s "
			f"(step {index + 1}/{self.controller.frame_count})"
		)
		if self.info is not None:
			self.info.set_text(self._info_text(simulation_time))
		self._sync_slider(simulation_time)
		return self.artists()

	def artists(self) -> tuple[object, ...]:
		"""Return every artist the animation may redraw."""

		artists: list[object] = list(self.scatters.values())
		artists.extend(self.labels.values())
		artists.extend(self.arrows)
		if self.info is not None:
			artists.append(self.info)
		return tuple(artists)

	def on_key(self, event: object) -> None:
		"""Handle one keyboard event."""

		assert self.controller is not None
		key = getattr(event, "key", None)
		if not isinstance(key, str):
			return

		controller = self.controller
		if key == " ":
			controller.toggle()
		elif key == "right":
			controller.pause()
			controller.step(1)
		elif key == "left":
			controller.pause()
			controller.step(-1)
		elif key == "shift+right":
			controller.pause()
			controller.step(10)
		elif key == "shift+left":
			controller.pause()
			controller.step(-10)
		elif key in {"ctrl+right", "control+right"}:
			controller.pause()
			controller.step(60)
		elif key in {"ctrl+left", "control+left"}:
			controller.pause()
			controller.step(-60)
		elif key == "home":
			controller.pause()
			controller.seek(0)
		elif key == "end":
			controller.pause()
			controller.seek(controller.frame_count - 1)
		elif key == "0":
			controller.pause()
			self.followed_robot = None
		elif key in {"+", "="}:
			controller.change_speed(1)
		elif key == "-":
			controller.change_speed(-1)
		elif key.isdigit() and key != "0":
			position = int(key) - 1
			if position < len(self.robot_ids):
				controller.pause()
				self.followed_robot = self.robot_ids[position]
		else:
			return

		self.apply()

	def on_slider(self, value: float) -> None:
		"""Seek to the time chosen on the slider."""

		if self.controller is None:
			return

		target = float(value)
		if abs(target - self.controller.current_time) < 1e-9:
			return

		self.controller.pause()
		self.controller.seek_time(target)
		self.apply()

	def _on_close(self, _event: object) -> None:
		"""Stop the playback timer when the window closes."""

		if self.animation is not None:
			self.animation.event_source.stop()

	def _apply_camera(self, frame: Mapping[str, Position]) -> None:
		"""Show the whole grid, or a window around the followed robot."""

		assert self.axes is not None
		rows = self.warehouse.rows
		columns = self.warehouse.columns

		if self.followed_robot is None:
			self.axes.set_xlim(0, columns)
			self.axes.set_ylim(rows, 0)
			return

		row, column = frame[self.followed_robot]
		width = min(columns, 2 * FOLLOW_RADIUS + 1)
		height = min(rows, 2 * FOLLOW_RADIUS + 1)
		left = min(max(0, column - width // 2), columns - width)
		top = min(max(0, row - height // 2), rows - height)
		self.axes.set_xlim(left, left + width)
		self.axes.set_ylim(top + height, top)

	def _draw_arrows(self, simulation_time: float) -> None:
		"""Draw one arrow per robot that moved at this simulation time."""

		assert self.axes is not None
		for arrow in self.arrows:
			arrow.remove()
		self.arrows.clear()

		for event in self.events_by_time.get(simulation_time, ()):
			from_row, from_column = event.from_position
			to_row, to_column = event.to_position
			self.arrows.append(
				self.axes.annotate(
					"",
					xy=(to_column + 0.5, to_row + 0.5),
					xytext=(from_column + 0.5, from_row + 0.5),
					arrowprops={
						"arrowstyle": "-|>",
						"color": ARROW_COLOR,
						"linewidth": 1.4,
					},
					zorder=7,
				)
			)

	def _info_text(self, simulation_time: float) -> str:
		"""Build the text panel shown on top of the grid."""

		assert self.controller is not None
		controller = self.controller
		state = "PLAYING" if controller.playing else "PAUSED"
		lines = [
			f"t={simulation_time:.0f}s  step {controller.index + 1}/"
			f"{controller.frame_count}  {state}  speed x{controller.speed}"
		]
		if self.followed_robot is not None:
			row, column = self.frames[controller.index][self.followed_robot]
			lines.append(f"following {self.followed_robot} at ({row}, {column})")
		moving = sorted(
			{
				event.robot_id
				for event in self.events_by_time.get(simulation_time, ())
			}
		)
		lines.append("moving: " + ", ".join(moving) if moving else "no robot moved")
		return "\n".join(lines)

	def _sync_slider(self, simulation_time: float) -> None:
		"""Move the slider without triggering another seek."""

		if self.slider is None:
			return
		if abs(float(self.slider.val) - simulation_time) < 1e-9:
			return
		self._syncing_slider = True
		self.slider.drawon = False
		try:
			self.slider.set_val(simulation_time)
		finally:
			self.slider.drawon = True
			self._syncing_slider = False

	def _group_events_by_time(self) -> dict[float, tuple[MovementEvent, ...]]:
		"""Bucket recorded steps by simulation time for arrow drawing."""

		grouped: dict[float, list[MovementEvent]] = defaultdict(list)
		for event in self.movement_events:
			grouped[event.simulation_time].append(event)
		return {time: tuple(events) for time, events in grouped.items()}
