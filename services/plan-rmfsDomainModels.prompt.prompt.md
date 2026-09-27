## Plan: Build RMFS Domain Models

The domain layer should stay small and explicit: define the core entities that represent RMFS concepts, keep them independent from Excel loading, visualization, and simulation services, and make them easy to extend later when Warehouse, orders, and algorithms are added.

**Architecture**
The clean architecture shape for this slice is: domain entities in `models/`, orchestration and parsing in `services/`, presentation in `visualization/`, and metrics in `statistics/`. The model layer should not know about Excel, matplotlib, or path-finding internals. Each class should only enforce its own invariants and expose minimal behavior that is safe for later reuse.

**Class responsibilities**
- `Cell`: represent one grid location and the generic metadata needed to classify an Excel value into a warehouse entity. It should own coordinates and a cell type, and act as the neutral base concept for the layout.
- `Shelf`: represent storage locations and their basic identity. It should extend or compose a cell concept, but remain simple and focused on shelf-specific state only.
- `Robot`: represent an autonomous mover with identity, position, and lightweight status/state needed for routing and statistics later.
- `Station`: represent a station in the warehouse, with a station category such as picking, replenishment, idle, or charging, plus position and identifiers.

**Steps**
1. Confirm the domain boundary by keeping the implementation limited to `models/` and avoiding any Warehouse or service-layer coupling. This depends on the architecture decision above.
2. Define the shared domain vocabulary first, likely through lightweight type hints or enums for cell and station categories, so the four classes use a consistent language. *Depends on step 1.*
3. Implement `Cell` as the base entity with coordinates, type, and a simple validity/identity model. Keep it independent of any loader or simulator logic.
4. Implement `Shelf` as a focused domain object that inherits from or is composed with `Cell` depending on the current code style choice. It should carry only shelf-specific fields and methods.
5. Implement `Robot` as a simple domain entity with position, status, and optional statistics-related fields that remain generic and future-proof.
6. Implement `Station` as the station entity with a station kind and coordinates, designed to support multiple station strategies later. This can be done in parallel with step 5 once the shared vocabulary exists.
7. Update `models/__init__.py` to expose the public domain API cleanly so future services can import from one place. *Depends on steps 3-6.*
8. Add or update minimal validation through focused import/type checks after the classes are written. Because the `tests/` folder is empty, the first verification will likely be a lightweight syntax/type check instead of a full test suite.

**Relevant files**
- `d:/RMFS-VSCODE-1/models/__init__.py` — package exports for the domain layer.
- `d:/RMFS-VSCODE-1/models/cell.py` — base grid entity.
- `d:/RMFS-VSCODE-1/models/shelf.py` — shelf-specific domain object.
- `d:/RMFS-VSCODE-1/models/robot.py` — robot entity and state.
- `d:/RMFS-VSCODE-1/models/station.py` — station entity and station category.
- `d:/RMFS-VSCODE-1/docs/copilot_context.md` — project constraints and naming guidance.

**Verification**
1. Run a focused syntax or import check on `models/` after implementation.
2. If types or exports are added, run the narrowest available lint/type validation for those files.
3. Do a quick manual review that the domain classes do not import services, visualization, or statistics modules.

**Decisions**
- Warehouse is intentionally excluded from this slice.
- The model layer should remain framework-free and not parse Excel or render visuals.
- The first pass should favor simple, readable classes over heavy abstractions.
- If inheritance between `Cell` and `Shelf` becomes awkward, prefer composition only if it keeps the API simpler and clearer for later Warehouse integration.