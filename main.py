from services.excel_loader import ExcelLoader

loader = ExcelLoader()

warehouse = loader.load("data/warehouse_test.xlsx")

print("Shelves:", warehouse.total_shelves())
print("Robots:", warehouse.total_robots())
print("Stations:", warehouse.total_stations())