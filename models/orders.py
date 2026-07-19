"""Domain model for RMFS orders.

Orders represent shelf- and pod-centric fulfillment requests in the RMFS
domain. The module intentionally stays independent from path planning,
robot assignment, Excel loading, and visualization so it can evolve with
future research without forcing changes into other layers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Iterable

from .shelf import Shelf


def _utc_now() -> datetime:
	"""Return a timezone-aware timestamp for order lifecycle events."""

	return datetime.now(timezone.utc)


class OrderStatus(str, Enum):
	"""Lifecycle states for an RMFS order.

	The status values are intentionally broad enough to support the current
	static-order workflow as well as future batching, dispatch, and
	cancellation research.
	"""

	CREATED = "created"
	BATCHED = "batched"
	RELEASED = "released"
	IN_PROGRESS = "in_progress"
	COMPLETED = "completed"
	CANCELLED = "cancelled"


class OrderPriority(str, Enum):
	"""Priority levels used to rank orders in future scheduling policies."""

	LOW = "low"
	NORMAL = "normal"
	HIGH = "high"
	CRITICAL = "critical"


@dataclass(slots=True)
class OrderLine:
	"""Represent one shelf request inside an RMFS order.

	An order line is shelf-centric: it identifies the requested shelf (pod)
	and the station or stations that should receive it. The model does not
	describe products, SKUs, or quantities because the current project scope is
	focused on shelf-level fulfillment only.

	Args:
		line_id: Optional application-level identifier for the line.
		shelf: Optional resolved :class:`~models.shelf.Shelf` reference.
		shelf_id: Optional stable shelf identifier. If omitted but ``shelf`` is
			provided, the shelf identifier is derived from the shelf object.
		target_station_ids: One or more station identifiers that should receive
			the shelf.
	"""

	line_id: str | None = None
	shelf: Shelf | None = None
	shelf_id: str | None = None
	target_station_ids: tuple[str, ...] = ()

	def __post_init__(self) -> None:
		"""Validate the line and normalize its shelf and station references."""

		if self.shelf is None and self.shelf_id is None:
			raise ValueError("either shelf or shelf_id must be provided")

		if self.shelf is not None:
			self._normalize_shelf_reference()

		self.target_station_ids = self._normalize_station_ids(self.target_station_ids)
		if not self.target_station_ids:
			raise ValueError("target_station_ids must contain at least one station id")

		if self.line_id is not None and not self.line_id:
			raise ValueError("line_id must not be empty when provided")

	def _normalize_shelf_reference(self) -> None:
		"""Keep shelf identity consistent when a shelf object is provided."""

		assert self.shelf is not None
		resolved_shelf_id = self.shelf.shelf_id

		if resolved_shelf_id is not None:
			if self.shelf_id is not None and self.shelf_id != resolved_shelf_id:
				raise ValueError("shelf_id does not match the provided shelf")
			self.shelf_id = resolved_shelf_id
			return

		if self.shelf_id is None:
			self.shelf_id = f"shelf-{self.shelf.row}-{self.shelf.column}"

	@staticmethod
	def _normalize_station_ids(target_station_ids: Iterable[str]) -> tuple[str, ...]:
		"""Remove duplicates and keep station ordering stable."""

		station_ids: list[str] = []
		for station_id in target_station_ids:
			if not isinstance(station_id, str):
				raise TypeError("target_station_ids must contain strings")
			station_id = station_id.strip()
			if not station_id:
				raise ValueError("target_station_ids must not contain empty strings")
			if station_id not in station_ids:
				station_ids.append(station_id)

		return tuple(station_ids)

	@property
	def station_count(self) -> int:
		"""Return the number of stations requested by this line."""

		return len(self.target_station_ids)

	@property
	def is_single_station_request(self) -> bool:
		"""Return ``True`` when this line targets exactly one station."""

		return self.station_count == 1

	@property
	def is_multi_station_request(self) -> bool:
		"""Return ``True`` when this line targets multiple stations."""

		return self.station_count > 1


@dataclass(slots=True)
class Order:
	"""Represent a shelf-centric RMFS order.

	The order is the demand-side aggregate for one or more shelf requests.
	It stores lifecycle metadata, priority, optional batching state, and the
	collection of order lines that describe which shelves should be moved to
	which stations. The class deliberately avoids any direct knowledge of path
	finding, robot assignment, or warehouse visualization.

	Args:
		order_id: Unique identifier for the order.
		lines: Shelf request lines that belong to the order.
		priority: Priority used by future dispatch and batching policies.
		status: Current lifecycle state of the order.
		created_at: Timestamp when the order entered the system.
		batch_id: Optional identifier linking the order to a batch.
		cancellation_reason: Optional human-readable cancellation reason.
	"""

	order_id: str
	lines: list[OrderLine] = field(default_factory=list)
	priority: OrderPriority = OrderPriority.NORMAL
	status: OrderStatus = OrderStatus.CREATED
	created_at: datetime = field(default_factory=_utc_now)
	updated_at: datetime = field(default_factory=_utc_now)
	released_at: datetime | None = None
	started_at: datetime | None = None
	completed_at: datetime | None = None
	cancelled_at: datetime | None = None
	batch_id: str | None = None
	cancellation_reason: str | None = None

	def __post_init__(self) -> None:
		"""Validate the order and normalize its line collection."""

		if not self.order_id:
			raise ValueError("order_id must not be empty")

		self.lines = list(self.lines)
		if not self.lines:
			raise ValueError("lines must contain at least one order line")

		for line in self.lines:
			if not isinstance(line, OrderLine):
				raise TypeError("lines must contain OrderLine instances")

	@property
	def line_count(self) -> int:
		"""Return the number of order lines in the order."""

		return len(self.lines)

	@property
	def shelf_count(self) -> int:
		"""Return the number of requested shelf references in the order."""

		return len(self.shelf_ids)

	@property
	def shelf_ids(self) -> tuple[str, ...]:
		"""Return the shelf identifiers requested by the order."""

		unique_ids: list[str] = []
		for line in self.lines:
			if line.shelf_id is None:
				continue
			if line.shelf_id not in unique_ids:
				unique_ids.append(line.shelf_id)
		return tuple(unique_ids)

	@property
	def target_station_ids(self) -> tuple[str, ...]:
		"""Return the unique station identifiers referenced by the order."""

		unique_ids: list[str] = []
		for line in self.lines:
			for station_id in line.target_station_ids:
				if station_id not in unique_ids:
					unique_ids.append(station_id)
		return tuple(unique_ids)

	@property
	def station_count(self) -> int:
		"""Return the number of unique stations referenced by the order."""

		return len(self.target_station_ids)

	@property
	def is_multi_shelf_order(self) -> bool:
		"""Return ``True`` when the order requests more than one shelf."""

		return self.shelf_count > 1

	@property
	def is_multi_station_order(self) -> bool:
		"""Return ``True`` when the order references more than one station."""

		return self.station_count > 1

	def add_line(self, line: OrderLine) -> None:
		"""Append an additional shelf request to the order.

		This supports future batching and dynamic order composition without
		coupling the model to scheduling policies.
		"""

		if not isinstance(line, OrderLine):
			raise TypeError("line must be an OrderLine instance")

		self.lines.append(line)
		self.updated_at = _utc_now()

	def mark_batched(self, batch_id: str | None = None) -> None:
		"""Mark the order as part of a batch.

		Batching is intentionally represented as state, not as scheduling logic,
		so the research layer can evolve batching policies independently.
		"""

		self.status = OrderStatus.BATCHED
		self.batch_id = batch_id
		self.updated_at = _utc_now()

	def release(self) -> None:
		"""Release the order for execution by the simulation layer."""

		self.status = OrderStatus.RELEASED
		self.released_at = _utc_now()
		self.updated_at = self.released_at

	def start(self) -> None:
		"""Mark the order as being actively processed."""

		self.status = OrderStatus.IN_PROGRESS
		self.started_at = _utc_now()
		self.updated_at = self.started_at

	def complete(self) -> None:
		"""Mark the order as completed."""

		self.status = OrderStatus.COMPLETED
		self.completed_at = _utc_now()
		self.updated_at = self.completed_at

	def cancel(self, reason: str | None = None) -> None:
		"""Cancel the order and capture an optional cancellation reason."""

		self.status = OrderStatus.CANCELLED
		self.cancelled_at = _utc_now()
		self.cancellation_reason = reason
		self.updated_at = self.cancelled_at
