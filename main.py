import time

from models.orders import Order, OrderLine
from services.excel_loader import ExcelLoader
from services.path_finder import PathFinder
from services.simulation_engine import SimulationEngine
from simulation.reporting import SimulationReport
from visualization.warehouse_animator import WarehouseAnimator

started_at = time.perf_counter()
print("Loading warehouse layout...", flush=True)
loader = ExcelLoader()
warehouse = loader.load("data/static-area-splitup.xlsx")

required_shelves = [shelf for shelf in warehouse.shelves if shelf.is_required]
picking_stations = [
	station
	for station in warehouse.stations
	if station.station_type.value == "picking"
]

engine = SimulationEngine(warehouse, PathFinder(warehouse))

if required_shelves and picking_stations:
	print(
		f"Running simulation for {len(required_shelves)} required shelves "
		f"using {len(warehouse.robots)} robots...",
		flush=True,
	)
	order_lines = [
		OrderLine(
			line_id=f"LINE-{index}",
			shelf=shelf,
			target_station_ids=tuple(
				station.station_id for station in picking_stations
			),
		)
		for index, shelf in enumerate(required_shelves, start=1)
	]
	order = Order(order_id="ORDER-1", lines=order_lines)
	engine.run([order])
	print(
		f"Simulation completed in {time.perf_counter() - started_at:.2f} seconds.",
		flush=True,
	)
else:
	print("No required shelves or picking stations found; skipping simulation.", flush=True)

print("Generating report...", flush=True)
report = SimulationReport(engine.statistics, engine.simulation_time)
report.print_report()

print("Replaying robot movement...", flush=True)
print(
	"Controls: space play/pause, left/right one step, shift+left/right 10 steps, "
	"ctrl+left/right 60 steps, home/end jump, 1-8 follow a robot, 0 full view, +/- speed",
	flush=True,
)
animator = WarehouseAnimator(
	warehouse=warehouse,
	movement_events=engine.movement_events,
	initial_robot_positions=engine.initial_robot_positions,
	title="RMFS Replay",
)

animator.show_interactive()
