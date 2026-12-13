"""Pure playback state for stepping through a recorded replay.

This module contains no drawing code. Pause, step, seek and speed changes are
plain state transitions, so they can be tested without opening a window.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from typing import Sequence


SPEED_PRESETS: tuple[int, ...] = (1, 2, 5, 10, 20, 50)


@dataclass(slots=True)
class ReplayController:
	"""Track which replay frame is shown and whether playback is running.

	Args:
		frame_times: Simulation time of every recorded frame, in order.
		index: Frame to show first.
		playing: Whether playback should advance on its own.
		speed: How many frames playback advances per animation tick.
	"""

	frame_times: Sequence[float]
	index: int = 0
	playing: bool = False
	speed: int = 1

	def __post_init__(self) -> None:
		"""Validate the frame list and clamp the starting state."""

		if not self.frame_times:
			raise ValueError("a replay needs at least one frame")
		self.index = min(max(0, self.index), self.frame_count - 1)
		self.speed = max(1, int(self.speed))

	@property
	def frame_count(self) -> int:
		"""Return how many frames the replay contains."""

		return len(self.frame_times)

	@property
	def current_time(self) -> float:
		"""Return the simulation time of the current frame."""

		return self.frame_times[self.index]

	@property
	def at_start(self) -> bool:
		"""Return whether the first frame is shown."""

		return self.index == 0

	@property
	def at_end(self) -> bool:
		"""Return whether the last frame is shown."""

		return self.index >= self.frame_count - 1

	def step(self, delta: int = 1) -> int:
		"""Move the current frame by ``delta`` frames and clamp the result."""

		if delta == 0:
			return self.index

		self.index = min(max(0, self.index + delta), self.frame_count - 1)
		if self.at_end:
			self.playing = False
		return self.index

	def seek(self, index: int) -> int:
		"""Jump to one specific frame index."""

		self.index = min(max(0, int(index)), self.frame_count - 1)
		if self.at_end:
			self.playing = False
		return self.index

	def seek_time(self, simulation_time: float) -> int:
		"""Jump to the frame closest to ``simulation_time``."""

		position = bisect_left(self.frame_times, simulation_time)
		if position >= self.frame_count:
			position = self.frame_count - 1
		elif position > 0:
			before = self.frame_times[position - 1]
			after = self.frame_times[position]
			if abs(simulation_time - before) <= abs(after - simulation_time):
				position -= 1
		return self.seek(position)

	def play(self) -> bool:
		"""Start playback unless the replay is already at its end."""

		if not self.at_end:
			self.playing = True
		return self.playing

	def pause(self) -> bool:
		"""Stop playback."""

		self.playing = False
		return self.playing

	def toggle(self) -> bool:
		"""Switch between playing and paused and return the new state."""

		return self.pause() if self.playing else self.play()

	def change_speed(self, direction: int) -> int:
		"""Move to the next or previous speed preset and return the new speed."""

		if direction == 0:
			return self.speed

		current = min(
			range(len(SPEED_PRESETS)),
			key=lambda preset: (abs(SPEED_PRESETS[preset] - self.speed), preset),
		)
		target = min(max(0, current + direction), len(SPEED_PRESETS) - 1)
		self.speed = SPEED_PRESETS[target]
		return self.speed

	def advance_playback(self) -> int:
		"""Advance by one speed step when playing and return the frame index."""

		if not self.playing:
			return self.index
		return self.step(self.speed)
