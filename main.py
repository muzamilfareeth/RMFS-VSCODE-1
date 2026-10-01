from models.orders import Order, OrderLine
from services.excel_loader import ExcelLoader
from services.path_finder import PathFinder
from services.simulation_engine import SimulationEngine
from simulation.reporting import SimulationReport
from visualization.warehouse_visualizer import WarehouseVisualizer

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

report = SimulationReport(engine.statistics, engine.simulation_time)
report.print_report()

visualizer = WarehouseVisualizer(warehouse)

visualizer.show()