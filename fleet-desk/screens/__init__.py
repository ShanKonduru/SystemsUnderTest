"""Screen objects for Fleet Desk, driven through native UI Automation (pywinauto, backend uia)."""

from .base import Screen, until
from .fleetdesk import EXE, RATING_TIMEOUT, FleetDesk, VehicleData, VehicleDialog

__all__ = ["EXE", "RATING_TIMEOUT", "FleetDesk", "Screen", "VehicleData", "VehicleDialog", "until"]
