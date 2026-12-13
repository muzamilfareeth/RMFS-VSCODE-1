"""Tests for the heap-based RMFS event scheduler."""

from __future__ import annotations

import unittest

from models.task import Task, TaskPhase
from simulation.event_scheduler import EventScheduler
from simulation.scheduled_task import ScheduledTask


def _make_task(task_id: str) -> Task:
    """Build a minimal task for scheduler tests."""

    return Task(
        task_id=task_id,
        order_id="ORDER-1",
        robot_id="R1",
        shelf_id="SHELF-1",
        station_id="S1",
        phase=TaskPhase.CREATED,
        original_shelf_position=(1, 1),
        shelf_is_carried=False,
        service_duration=15.0,
        failure_reason=None,
        line_id=None,
    )


def _schedule(scheduler: EventScheduler, task_id: str, time: float) -> None:
    """Schedule one task at the given simulation time."""

    scheduler.schedule(ScheduledTask(task=_make_task(task_id), next_event_time=time))


class EventSchedulerTest(unittest.TestCase):
    """Verify ordering, readiness, and duplicate handling."""

    def test_pops_in_time_then_scheduling_order(self) -> None:
        scheduler = EventScheduler()
        _schedule(scheduler, "T-B", 5.0)
        _schedule(scheduler, "T-A", 5.0)
        _schedule(scheduler, "T-C", 3.0)

        ready = scheduler.pop_ready_tasks(5.0)

        self.assertEqual(
            [scheduled.task.task_id for scheduled in ready],
            ["T-C", "T-B", "T-A"],
        )
        self.assertEqual(scheduler.pending_count(), 0)

    def test_only_ready_tasks_are_popped(self) -> None:
        scheduler = EventScheduler()
        _schedule(scheduler, "T-A", 2.0)
        _schedule(scheduler, "T-B", 7.0)

        ready = scheduler.pop_ready_tasks(2.0)

        self.assertEqual([scheduled.task.task_id for scheduled in ready], ["T-A"])
        self.assertEqual(scheduler.pending_count(), 1)
        self.assertEqual(scheduler.next_event_time(), 7.0)

    def test_duplicate_task_is_rejected_until_popped(self) -> None:
        scheduler = EventScheduler()
        _schedule(scheduler, "T-A", 1.0)

        with self.assertRaises(ValueError):
            _schedule(scheduler, "T-A", 2.0)

        scheduler.pop_ready_tasks(1.0)
        _schedule(scheduler, "T-A", 2.0)

        self.assertEqual(scheduler.pending_count(), 1)

    def test_cancelled_event_is_not_popped(self) -> None:
        scheduler = EventScheduler()
        _schedule(scheduler, "T-A", 1.0)
        _schedule(scheduler, "T-B", 2.0)

        self.assertTrue(scheduler.cancel("T-A"))
        self.assertFalse(scheduler.cancel("T-A"))
        self.assertEqual(scheduler.pending_count(), 1)
        self.assertEqual(scheduler.advance_time(), 2.0)

        ready = scheduler.pop_ready_tasks(5.0)

        self.assertEqual([scheduled.task.task_id for scheduled in ready], ["T-B"])

    def test_cancelled_task_can_be_scheduled_again(self) -> None:
        scheduler = EventScheduler()
        _schedule(scheduler, "T-A", 1.0)
        scheduler.cancel("T-A")
        _schedule(scheduler, "T-A", 3.0)

        ready = scheduler.pop_ready_tasks(5.0)

        self.assertEqual([scheduled.task.task_id for scheduled in ready], ["T-A"])

    def test_empty_scheduler_reports_no_time(self) -> None:
        scheduler = EventScheduler()

        self.assertIsNone(scheduler.next_event_time())
        self.assertIsNone(scheduler.advance_time())
        self.assertEqual(scheduler.pop_ready_tasks(100.0), ())


if __name__ == "__main__":
    unittest.main()
