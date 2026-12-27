"""Serve individual Food portions through the same checkout used by shops."""

from pathlib import Path

from ...assets import BuildingAsset
from .._interior import InteriorPrefab, dining_template


class Canteen(InteriorPrefab):
    @classmethod
    def load(cls, *, tables=None, seats=None, products=None, **overrides) -> BuildingAsset:
        template, rooms, items = dining_template(Path(__file__).with_name("template.json"), tables, seats)
        rooms["dining"]["items"] = items + rooms["dining"]["items"]
        defaults = template.pop("products")
        menu = defaults if products is None else products
        if not isinstance(menu, dict) or not menu:
            raise ValueError("食堂需要按商品码配置至少一种餐品。")
        asset = cls._asset(template, **overrides)
        register = asset.get_room("serving").get_item("checkout")
        for code, spec in menu.items():
            if not isinstance(spec, dict) or spec.get("type", "food") != "food":
                raise ValueError(f"食堂餐品 {code} 必须是食物。")
            fields = {"type": "food", "description": f"来自{asset.name}。", **spec}
            register.add_product(code, **fields)
        return asset

    def generate_rooms(self, *, tables=None, seats=None, products=None, owner=None):
        if owner is None:
            owner = self.building.owner if self.building.owner != "public" else self.building.name + "店主"
        if not isinstance(owner, str) or not owner.strip() or owner == "public":
            raise ValueError("食堂需要有效的经营者。")
        asset = self.load(name=self.building.name, tables=tables, seats=seats, products=products)
        self._install(asset)
        self.building.set_owner(owner)
