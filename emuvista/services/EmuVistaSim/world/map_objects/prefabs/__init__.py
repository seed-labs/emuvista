"""Reusable items and building presets with their own fixtures and layouts."""

from .classroom import Classroom
from .dormitory import Dormitory
from .supermarket import Supermarket

__all__ = ["BUILDING_PREFABS", "Classroom", "Dormitory", "Supermarket", "room_directory"]

BUILDING_PREFABS = {"supermarket": Supermarket}


def room_directory(building):
    if (building.building_profile or {}).get("building_type") == "dormitory":
        return Dormitory.directory(building)
    return building.room_list()
