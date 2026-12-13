"""Tests for replaying recorded robot movement with matplotlib."""

from __future__ import annotations

import unittest

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt

from models.robot import Robot
from models.warehouse import Warehouse
from simulation.motion import MovementEvent
from visualization.warehouse_animator import WarehouseAnimator


def _build_warehouse() -> Warehouse:
    """Build a tiny warehouse with one robot."""

    warehouse = Warehouse(rows=3, columns=5)
    warehouse.add_robot(Robot(robot_id="R1", row=0, column=0))
    return warehouse


def _build_events() -> list[MovementEvent]:
    """Return three recorded one-cell steps for the robot."""

    return [
        MovementEvent("R1", (0, 0), (0, 1), 1.0, "TASK-1", None),
        MovementEvent("R1", (0, 1), (1, 1), 2.0, "TASK-1", "SHELF-1"),
        MovementEvent("R1", (1, 1), (1, 2), 3.0, "TASK-1", "SHELF-1"),
    ]


class WarehouseAnimatorTest(unittest.TestCase):
    """Verify replay timing, filtering, and rendering."""

    def setUp(self) -> None:
        self.warehouse = _build_warehouse()
        self.events = _build_events()
        self.animator = WarehouseAnimator(
            warehouse=self.warehouse,
            movement_events=self.events,
            initial_robot_positions={"R1": (0, 0)},
        )

    def test_positions_follow_recorded_events(self) -> None:
        self.assertEqual(self.animator.positions_at(0.0), {"R1": (0, 0)})
        self.assertEqual(self.animator.positions_at(1.0), {"R1": (0, 1)})
        self.assertEqual(self.animator.positions_at(2.5), {"R1": (1, 1)})
        self.assertEqual(self.animator.positions_at(3.0), {"R1": (1, 2)})

    def test_default_frames_advance_one_second(self) -> None:
        self.assertEqual(self.animator.effective_steps_per_frame(), 1)
        self.assertEqual(self.animator.frame_times(), (0.0, 1.0, 2.0, 3.0))

    def test_frame_positions_match_frame_times(self) -> None:
        frames = self.animator.frame_positions()

        self.assertEqual(len(frames), 4)
        self.assertEqual(frames[0], {"R1": (0, 0)})
        self.assertEqual(frames[3], {"R1": (1, 2)})

    def test_step_size_collapses_frames(self) -> None:
        animator = WarehouseAnimator(
            warehouse=self.warehouse,
            movement_events=self.events,
            initial_robot_positions={"R1": (0, 0)},
            steps_per_frame=2,
        )

        self.assertEqual(animator.frame_times(), (0.0, 2.0, 3.0))
        self.assertEqual(animator.frame_positions()[-1], {"R1": (1, 2)})

    def test_time_window_filters_the_replay(self) -> None:
        animator = WarehouseAnimator(
            warehouse=self.warehouse,
            movement_events=self.events,
            initial_robot_positions={"R1": (0, 0)},
            start_time=2.0,
            end_time=3.0,
        )

        self.assertEqual(animator.frame_times(), (2.0, 3.0))
        self.assertEqual(animator.frame_positions()[0], {"R1": (1, 1)})

    def test_invalid_time_window_is_rejected(self) -> None:
        animator = WarehouseAnimator(
            warehouse=self.warehouse,
            movement_events=self.events,
            initial_robot_positions={"R1": (0, 0)},
            start_time=3.0,
            end_time=1.0,
        )

        with self.assertRaises(ValueError):
            animator.frame_times()

    def test_large_layout_uses_a_coarser_default(self) -> None:
        large = Warehouse(rows=60, columns=60)
        animator = WarehouseAnimator(
            warehouse=large,
            movement_events=[],
            initial_robot_positions={},
        )

        self.assertEqual(animator.effective_steps_per_frame(), 20)

    def test_render_builds_a_figure_and_animation(self) -> None:
        figure, axes, animation = self.animator.render()

        self.assertIsNotNone(animation)
        self.assertEqual(axes.get_xlim(), (0, self.warehouse.columns))
        self.assertIn("RMFS Replay", axes.get_title())
        animation._init_draw()
        plt.close(figure)


if __name__ == "__main__":
    unittest.main()
