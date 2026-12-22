"""Load a supermarket and configure merchandise without changing its UE fixtures."""

from pathlib import Path

from ...assets.building_asset import BuildingAsset, Layout
from ...assets.catalog import read_object
from ...models.building import Building
from ...models.items.cash_register import Listing
from .layout import compact, randomize


class Supermarket:
    """Load the preset before generation and stock a specific store after placement."""

    @staticmethod
    def resolve_layout(mode: str | Layout | None) -> Layout | None:
        if callable(mode):
            return mode
        if mode is None or mode == "random":
            return randomize
        if mode == "standard":
            return None
        if mode == "compact":
            return compact
        raise ValueError(f"超市不支持 {mode!r} 布局。")

    @classmethod
    def load(cls, *, layout: str | Layout | None = None, **overrides) -> BuildingAsset:
        template = read_object(Path(__file__).with_name("template.json"))
        return BuildingAsset.from_dict(template, layout=cls.resolve_layout(layout), **overrides)

    def __init__(self, building: Building, *, owner: str):
        if not owner.strip() or owner == "public":
            raise ValueError("超市上架商品前需要指定店主。")
        self.building = building
        self.floor = building.get_room("sales_floor")
        self.checkout = self.floor.get_item("checkout")
        self.displays = {
            item.local_code: item for item in self.floor.items
            if item.category in {"produce", "bread", "fridge", "stock"}
        }
        building.set_owner(owner)
        self.checkout.description = "营业厅内用 buy 商品名 付款，商品自动放入背包。"

    @staticmethod
    def shop_store(building: Building) -> dict:
        """Shop maps each store-local code to a numeric WooCommerce product."""
        checkout = building.get_room("sales_floor").get_item("checkout")
        listings = [
            {"item": code, "title": entry.name, "description": entry.description or "",
             "priceMinor": entry.price_minor, "stock": entry.stock}
            for code, entry in checkout.catalog.items()
        ]
        return {"name": building.name, "listings": listings}

    def add_product(self, code: str | None = None, name: str = "", *, price, stock: int | None = None,
                    type: str | None = None, display: str | None = None) -> Listing:
        """Register an offer. An optional fixture supplies descriptive text only."""
        if display is not None and display not in self.displays:
            raise ValueError(f"当前布局没有陈列位 {display!r}，可选：{', '.join(self.displays)}。")
        source = self.building.name
        if display is not None:
            source += "的" + self.displays[display].name
        return self.checkout.add_product(code, name, price=price, stock=stock, type=type,
                                         description=f"来自{source}。")
