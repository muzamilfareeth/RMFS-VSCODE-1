"""Excel loader for the RMFS warehouse layout.

This service converts a spreadsheet layout into the domain model. It keeps
file parsing outside the Warehouse entity so the domain layer stays clean and
the loader can evolve independently from the core model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from models import Robot, RobotStatus, Shelf, Station, StationType
from models.warehouse import Warehouse


@dataclass(slots=True)
class ExcelLoader:
	"""Load an RMFS warehouse from an Excel file.

	The loader interprets integer codes from the first worksheet and creates
	the matching domain entities inside a :class:`Warehouse` object.
	"""

	sheet_name: int | str = 0
	code_map: dict[int, str] = field(
		default_factory=lambda: {
			0: "empty",
			1: "shelf",
			2: "required_shelf",
			3: "picking_station",
			4: "replenishment_station",
			5: "idle_station",
			6: "charging_station",
			7: "robot_starting_position",
		}
	)

	def load(self, file_path: str | Path) -> Warehouse:
		"""Read an Excel file and build a :class:`Warehouse` from it.

		Args:
			file_path: Path to the Excel file containing the warehouse layout.

		Returns:
			A warehouse populated with shelves, robots, and stations.
		"""

		excel_path = Path(file_path)
		if not excel_path.exists():
			raise FileNotFoundError(f"Excel file not found: {excel_path}")

		frame = pd.read_excel(excel_path, sheet_name=self.sheet_name, header=None)
		warehouse = Warehouse(rows=int(frame.shape[0]), columns=int(frame.shape[1]))

		robot_count = 0
		station_count = 0

		for row_index, row in frame.iterrows():
			for column_index, raw_value in row.items():
				code = self._normalize_code(raw_value)

				if code == 0:
					continue
				if code == 1:
					warehouse.add_shelf(Shelf(row=int(row_index), column=int(column_index)))
				elif code == 2:
					warehouse.add_shelf(
						Shelf(
							row=int(row_index),
							column=int(column_index),
							is_required=True,
						)
					)
				elif code in self._station_type_map():
					station_count += 1
					warehouse.add_station(
						Station(
							station_id=f"S{station_count}",
							row=int(row_index),
							column=int(column_index),
							station_type=self._station_type_map()[code],
						)
					)
				elif code == 7:
					robot_count += 1
					warehouse.add_robot(
						Robot(
							robot_id=f"R{robot_count}",
							row=int(row_index),
							column=int(column_index),
							status=RobotStatus.IDLE,
						)
					)

		return warehouse

	def _normalize_code(self, raw_value: object) -> int:
		"""Convert a raw cell value into an integer layout code."""

		if pd.isna(raw_value):
			return 0

		try:
			code = int(raw_value)
		except (TypeError, ValueError) as exc:
			raise ValueError(f"Unsupported Excel value: {raw_value!r}") from exc

		if code not in self.code_map:
			raise ValueError(f"Unsupported warehouse code: {code}")

		return code

	def _station_type_map(self) -> dict[int, StationType]:
		"""Map numeric spreadsheet codes to station types."""

		return {
			3: StationType.PICKING,
			4: StationType.REPLENISHMENT,
			5: StationType.IDLE,
			6: StationType.CHARGING,
		}
