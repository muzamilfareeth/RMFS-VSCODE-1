"""Centralized color configuration for RMFS entities.

This module only defines shared color values. It does not contain any
visualization logic.
"""

from __future__ import annotations

from typing import Final


ENTITY_COLORS: Final[dict[str, str]] = {
	"empty": "#FFFFFF",
	"shelf": "#808080",
	"required_shelf":  "#00AA00",
	"picking_station": "#2E86DE",
	"replenishment_station": "#27AE60",
	"idle_station": "#95A5A6",
	"charging_station": "#F1C40F",
	"robot": "#E74C3C",
}

DEFAULT_ENTITY_COLOR: Final[str] = "#D3D3D3"
