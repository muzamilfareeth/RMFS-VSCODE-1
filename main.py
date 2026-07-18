from services.excel_loader import ExcelLoader
from visualization.warehouse_visualizer import WarehouseVisualizer

loader = ExcelLoader()
warehouse = loader.load("data/warehouse_test.xlsx")

visualizer = WarehouseVisualizer(warehouse)

visualizer.show()