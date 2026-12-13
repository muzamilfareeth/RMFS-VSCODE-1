"""Tests for replaying recorded robot movement with matplotlib."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt

from models.robot import Robot
from models.shelf import Shelf
from models.station import Station
from models.warehouse import Warehouse
from simulation.motion import MovementEvent
from visualization.interactive_replay import InteractiveReplay
from visualization.replay_controller import ReplayController
from visualization.warehouse_animator import WarehouseAnimator
from visualization.warehouse_visualizer import WarehouseVisualizer, figure_size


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

    def test_large_layout_figure_is_capped(self) -> None:
        big = Warehouse(rows=101, columns=100)
        width, height = figure_size(big)

        self.assertLessEqual(max(width, height), 12.0)
        self.assertGreaterEqual(min(width, height), 6.0)

    def test_small_layout_keeps_a_readable_size(self) -> None:
        width, height = figure_size(self.warehouse)

        self.assertGreaterEqual(min(width, height), 6.0)


class WarehouseVisualizerTest(unittest.TestCase):
    """Verify the static layer stays cheap to redraw."""

    def test_layout_uses_one_image_instead_of_per_cell_patches(self) -> None:
        warehouse = Warehouse(rows=6, columns=6)
        warehouse.add_station(Station(station_id="S1", row=0, column=0))
        warehouse.add_shelf(Shelf(row=2, column=2, shelf_id="A"))
        figure, axes = plt.subplots()

        WarehouseVisualizer(warehouse).draw_layout(axes)

        self.assertEqual(len(axes.images), 1)
        self.assertEqual(len(axes.patches), 1)
        plt.close(figure)


class ReplayControllerTest(unittest.TestCase):
    """Verify pause, step, seek and speed without a drawing window."""

    def setUp(self) -> None:
        self.controller = ReplayController((0.0, 1.0, 2.0, 3.0))

    def test_starts_paused_at_the_first_frame(self) -> None:
        self.assertFalse(self.controller.playing)
        self.assertEqual(self.controller.index, 0)
        self.assertEqual(self.controller.current_time, 0.0)
        self.assertTrue(self.controller.at_start)

    def test_step_forward_and_back_clamps_at_both_ends(self) -> None:
        self.assertEqual(self.controller.step(2), 2)
        self.assertEqual(self.controller.step(-5), 0)
        self.assertEqual(self.controller.step(99), 3)
        self.assertTrue(self.controller.at_end)

    def test_playback_stops_when_the_last_frame_is_reached(self) -> None:
        self.controller.play()
        self.controller.seek(2)
        self.assertTrue(self.controller.playing)
        self.controller.advance_playback()
        self.assertEqual(self.controller.index, 3)
        self.assertFalse(self.controller.playing)

    def test_seek_time_chooses_the_nearest_frame(self) -> None:
        self.assertEqual(self.controller.seek_time(2.4), 2)
        self.assertEqual(self.controller.seek_time(2.6), 3)
        self.assertEqual(self.controller.seek_time(-4), 0)

    def test_speed_moves_between_presets(self) -> None:
        self.assertEqual(self.controller.change_speed(1), 2)
        self.assertEqual(self.controller.change_speed(1), 5)
        self.assertEqual(self.controller.change_speed(-1), 2)
        self.assertEqual(self.controller.change_speed(-99), 1)

    def test_toggle_switches_playing_state(self) -> None:
        self.assertTrue(self.controller.toggle())
        self.assertFalse(self.controller.toggle())

    def test_empty_replay_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ReplayController(())


class InteractiveReplayTest(unittest.TestCase):
    """Verify keyboard stepping, seeking, and camera follow."""

    def setUp(self) -> None:
        self.warehouse = Warehouse(rows=40, columns=40)
        self.warehouse.add_robot(Robot(robot_id="R1", row=20, column=20))
        self.warehouse.add_robot(Robot(robot_id="R2", row=5, column=5))
        self.events = [
            MovementEvent("R1", (20, 20), (20, 21), 1.0, "TASK-1", None),
            MovementEvent("R1", (20, 21), (20, 22), 2.0, "TASK-1", None),
            MovementEvent("R2", (5, 5), (5, 6), 2.0, "TASK-2", "SHELF-2"),
        ]
        self.replay = InteractiveReplay(
            warehouse=self.warehouse,
            frames=(
                {"R1": (20, 20), "R2": (5, 5)},
                {"R1": (20, 21), "R2": (5, 5)},
                {"R1": (20, 22), "R2": (5, 6)},
            ),
            frame_times=(0.0, 1.0, 2.0),
            movement_events=self.events,
        )
        self.figure, self.axes, self.animation = self.replay.build()

    def tearDown(self) -> None:
        self.animation._init_draw()
        self.animation.event_source.stop()
        plt.close(self.figure)

    def _offset(self, robot_id: str) -> tuple[float, float]:
        offsets = self.replay.scatters[robot_id].get_offsets()
        return tuple(offsets[0].tolist())

    def test_build_starts_paused_on_the_first_frame(self) -> None:
        self.assertFalse(self.replay.controller.playing)
        self.assertEqual(self._offset("R1"), (20.5, 20.5))
        self.assertIn("RMFS Replay", self.axes.get_title())

    def test_right_arrow_moves_exactly_one_step(self) -> None:
        self.replay.on_key(SimpleNamespace(key="right"))

        self.assertEqual(self.replay.controller.index, 1)
        self.assertEqual(self._offset("R1"), (21.5, 20.5))
        self.assertIn("step 2/3", self.axes.get_title())

    def test_left_arrow_moves_back_one_step(self) -> None:
        self.replay.controller.seek(2)
        self.replay.on_key(SimpleNamespace(key="left"))

        self.assertEqual(self.replay.controller.index, 1)
        self.assertEqual(self._offset("R1"), (21.5, 20.5))

    def test_space_toggles_play(self) -> None:
        self.replay.on_key(SimpleNamespace(key=" "))
        self.assertTrue(self.replay.controller.playing)

        self.replay.on_key(SimpleNamespace(key=" "))
        self.assertFalse(self.replay.controller.playing)

    def test_shift_and_ctrl_arrows_jump_further(self) -> None:
        self.replay.on_key(SimpleNamespace(key="shift+right"))
        self.assertEqual(self.replay.controller.index, 2)

        self.replay.on_key(SimpleNamespace(key="ctrl+left"))
        self.assertEqual(self.replay.controller.index, 0)

    def test_home_and_end_jump_to_both_ends(self) -> None:
        self.replay.on_key(SimpleNamespace(key="end"))
        self.assertEqual(self.replay.controller.index, 2)

        self.replay.on_key(SimpleNamespace(key="home"))
        self.assertEqual(self.replay.controller.index, 0)

    def test_following_a_robot_zooms_the_view(self) -> None:
        self.assertEqual(self.axes.get_xlim(), (0, self.warehouse.columns))

        self.replay.on_key(SimpleNamespace(key="1"))

        self.assertEqual(self.replay.followed_robot, "R1")
        left, right = self.axes.get_xlim()
        self.assertLess(right - left, self.warehouse.columns)
        self.assertLessEqual(left, 20)
        self.assertGreaterEqual(right, 21)

    def test_zero_returns_to_the_full_view(self) -> None:
        self.replay.on_key(SimpleNamespace(key="1"))
        self.replay.on_key(SimpleNamespace(key="0"))

        self.assertIsNone(self.replay.followed_robot)
        self.assertEqual(self.axes.get_xlim(), (0, self.warehouse.columns))

    def test_slider_seek_changes_the_frame(self) -> None:
        self.replay.on_slider(2.0)

        self.assertEqual(self.replay.controller.index, 2)
        self.assertEqual(self._offset("R1"), (22.5, 20.5))
        self.assertEqual(self._offset("R2"), (6.5, 5.5))

    def test_unknown_key_is_ignored(self) -> None:
        before = self.replay.controller.index
        self.replay.on_key(SimpleNamespace(key="q"))

        self.assertEqual(self.replay.controller.index, before)

    def test_speed_keys_change_the_preset(self) -> None:
        self.replay.on_key(SimpleNamespace(key="+"))
        self.assertEqual(self.replay.controller.speed, 2)

        self.replay.on_key(SimpleNamespace(key="-"))
        self.assertEqual(self.replay.controller.speed, 1)


if __name__ == "__main__":
    unittest.main()
