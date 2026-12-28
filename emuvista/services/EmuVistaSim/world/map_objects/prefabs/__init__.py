"""Reusable items and building presets with their own fixtures and layouts."""

from .canteen import Canteen
from .classroom import Classroom
from .dormitory import Dormitory
from .hospital import Hospital
from .office import Office
from .restaurant import Restaurant
from .supermarket import Supermarket

__all__ = [
    "BUILDING_PREFABS", "INTERIOR_PREFABS", "SITE_PREFABS",
    "Canteen", "Classroom", "Dormitory", "Hospital", "Office", "Restaurant", "Supermarket", "room_directory",
]

# The same facility can fill an existing footprint or supply a new street asset.
INTERIOR_PREFABS = {"hospital": Hospital, "restaurant": Restaurant, "canteen": Canteen, "office": Office}
BUILDING_PREFABS = {"supermarket": Supermarket, **INTERIOR_PREFABS}
SITE_PREFABS = {"hospital": Hospital}


def room_directory(building):
    if (building.building_profile or {}).get("building_type") == "dormitory":
        return Dormitory.directory(building)
    return building.room_list()
