"""Lightweight event storage for the RMFS simulation."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Event:
    """Represent an immutable simulation event."""

    event_type: str
    simulation_time: float


class EventStore:
    """Store and query immutable RMFS simulation events."""

    def __init__(self) -> None:
        """Initialize an empty event store."""

        self._events: list[Event] = []

    def record(self, event: Event) -> None:
        """Append an event to the store."""

        if not isinstance(event, Event):
            raise TypeError("event must be an Event instance")

        self._events.append(event)

    def all_events(self) -> tuple[Event, ...]:
        """Return all recorded events in insertion order."""

        return tuple(self._events)

    def events_of_type(self, event_type: str) -> tuple[Event, ...]:
        """Return recorded events matching ``event_type``."""

        return tuple(event for event in self._events if event.event_type == event_type)

    def event_count(self) -> int:
        """Return the number of recorded events."""

        return len(self._events)
