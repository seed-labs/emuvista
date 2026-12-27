"""A restaurant with public tables and a separate private dining room."""

from pathlib import Path

from ...assets import BuildingAsset
from .._interior import InteriorPrefab, dining_template, table_items


class Restaurant(InteriorPrefab):
    @classmethod
    def load(cls, *, tables=None, seats=None, **overrides) -> BuildingAsset:
        template, rooms, items = dining_template(Path(__file__).with_name("template.json"), tables, seats)
        rooms["dining"]["items"].extend(items)
        rooms["private"]["items"].extend(table_items(1, template.pop("private_seats")))
        return cls._asset(template, **overrides)

    def generate_rooms(self, *, tables=None, seats=None):
        self._install(self.load(tables=tables, seats=seats))
