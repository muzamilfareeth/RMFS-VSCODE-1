"""Replay animation for recorded RMFS robot movement.

The simulation records one ``MovementEvent`` per robot step. This module turns
those events into an animation that replays the run after it has finished,
instead of showing only the final warehouse state.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping, Sequence

import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from models.warehouse import Warehouse
from simulation.motion import MovementEvent, Position

from .colors import ENTITY_COLORS
from .interactive_replay import InteractiveReplay
from .warehouse_visualizer import WarehouseVisualizer, figure_size


@dataclass(slots=True)
class WarehouseAnimator:
	"""Animate recorded robot movement over a warehouse layout.

	Args:
		warehouse: Warehouse to draw behind the robots.
		movement_events: Recorded steps, normally ``SimulationEngine``'s
			``movement_events`` list.
		initial_robot_positions: Robot positions at simulation time zero.
		title: Plot title.
		steps_per_frame: Simulation seconds advanced per animation frame. When
			``None``, small layouts use one second and large layouts use ten.
		start_time: Optional replay start time, inclusive.
		end_time: Optional replay end time, inclusive.
		interval_ms: Delay between animation frames in milliseconds.
	"""

	warehouse: Warehouse
	movement_events: Sequence[MovementEvent]
	initial_robot_positions: Mapping[str, Position]
	title: str = "RMFS Replay"
	steps_per_frame: int | None = None
	start_time: float | None = None
	end_time: float | None = None
	interval_ms: int = 200
	animation: FuncAnimation | None = field(default=None, init=False)
	interactive: InteractiveReplay | None = field(default=None, init=False)

	def effective_steps_per_frame(self) -> int:
		"""Return the frame step, using a larger default for large layouts."""

		if self.steps_per_frame is not None:
			return max(1, int(self.steps_per_frame))
		if self.warehouse.rows * self.warehouse.columns > 2500:
			return 20
		return 1

	def time_window(self) -> tuple[float, float]:
		"""Return the inclusive replay window in simulation seconds."""

		events = tuple(self.movement_events)
		last_event = max(
			(event.simulation_time for event in events),
			default=0.0,
		)
		start = 0.0 if self.start_time is None else self.start_time
		end = last_event if self.end_time is None else self.end_time
		if end < start:
			raise ValueError("end_time must be greater than or equal to start_time")
		return start, end

	def frame_times(self, step: int | None = None) -> tuple[float, ...]:
		"""Return the simulation time shown on each animation frame.

		Args:
			step: Optional override for the simulation seconds per frame. The
				interactive replay passes ``1`` so every robot step is visible.
		"""

		start, end = self.time_window()
		if step is None:
			step = self.effective_steps_per_frame()
		step = max(1, int(step))
		count = max(1, math.ceil((end - start) / step))
		times = [
			start + index * step
			for index in range(count + 1)
			if start + index * step <= end
		]
		if not times:
			times.append(start)
		if times[-1] < end:
			times.append(end)
		return tuple(times)

	def positions_at(self, simulation_time: float) -> dict[str, Position]:
		"""Return every robot position at a simulation time."""

		positions: dict[str, Position] = dict(self.initial_robot_positions)
		for event in sorted(
			self.movement_events,
			key=lambda item: item.simulation_time,
		):
			if event.simulation_time > simulation_time:
				break
			positions[event.robot_id] = event.to_position
		return positions

	def frame_positions(
		self,
		step: int | None = None,
	) -> tuple[dict[str, Position], ...]:
		"""Return the robot positions for every animation frame.

		Args:
			step: Optional override for the simulation seconds per frame.
		"""

		positions: dict[str, Position] = dict(self.initial_robot_positions)
		frames: list[dict[str, Position]] = []
		event_index = 0
		events = sorted(
			self.movement_events,
			key=lambda item: item.simulation_time,
		)

		for simulation_time in self.frame_times(step):
			while (
				event_index < len(events)
				and events[event_index].simulation_time <= simulation_time
			):
				event = events[event_index]
				positions[event.robot_id] = event.to_position
				event_index += 1
			frames.append(dict(positions))

		return tuple(frames)

	def render(self) -> tuple[Figure, Axes, FuncAnimation]:
		"""Build the replay figure and animation without displaying it."""

		figure, axes = plt.subplots(figsize=figure_size(self.warehouse))
		WarehouseVisualizer(self.warehouse, self.title).draw_layout(axes)

		frames = self.frame_positions()
		times = self.frame_times()
		robot_ids = sorted(self.initial_robot_positions)
		scatters: dict[str, object] = {}
		labels: dict[str, object] = {}

		for robot_id in robot_ids:
			row, column = frames[0][robot_id]
			scatters[robot_id] = axes.scatter(
				column + 0.5,
				row + 0.5,
				s=220,
				c=ENTITY_COLORS["robot"],
				marker="o",
				edgecolors="#1F1F1F",
				linewidths=1.0,
				zorder=5,
			)
			labels[robot_id] = axes.text(
				column + 0.5,
				row + 0.5,
				robot_id,
				ha="center",
				va="center",
				fontsize=8,
				color="#FFFFFF",
				zorder=6,
			)

		def update(frame_index: int) -> tuple[object, ...]:
			frame = frames[frame_index]
			for robot_id in robot_ids:
				row, column = frame[robot_id]
				scatters[robot_id].set_offsets([(column + 0.5, row + 0.5)])
				labels[robot_id].set_position((column + 0.5, row + 0.5))
			axes.set_title(f"{self.title} - t={times[frame_index]:.0f}s")
			return tuple(scatters.values()) + tuple(labels.values())

		animation = FuncAnimation(
			figure,
			update,
			frames=len(frames),
			interval=max(1, self.interval_ms),
			repeat=False,
			blit=False,
		)
		axes.set_title(f"{self.title} - t={times[0]:.0f}s")
		figure.tight_layout()
		self.animation = animation
		return figure, axes, animation

	def save(self, path: str, fps: float | None = None) -> None:
		"""Render the replay and save it to ``path`` (for example a gif)."""

		_, _, animation = self.render()
		animation.save(
			path,
			fps=fps if fps is not None else 1000.0 / max(1, self.interval_ms),
		)

	def show(self) -> tuple[Figure, Axes, FuncAnimation]:
		"""Render the replay and display it in an interactive window."""

		figure, axes, animation = self.render()
		plt.show()
		return figure, axes, animation

	def show_interactive(self) -> InteractiveReplay:
		"""Display the replay with pause, step, seek and follow controls.

		Frames are recorded at one simulation second each, so a single arrow
		key press shows exactly one robot step.
		"""

		replay = InteractiveReplay(
			warehouse=self.warehouse,
			frames=self.frame_positions(step=1),
			frame_times=self.frame_times(step=1),
			movement_events=self.movement_events,
			title=self.title,
			interval_ms=self.interval_ms,
		)
		replay.build()
		self.interactive = replay
		plt.show()
		return replay
