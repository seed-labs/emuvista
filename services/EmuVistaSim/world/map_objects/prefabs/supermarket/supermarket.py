"""Load a supermarket and configure merchandise without changing its UE fixtures."""

from pathlib import Path

from ...assets.building_asset import BuildingAsset, Layout
from ...assets.catalog import read_object
from ...models.building import Building
from ...models.item import Item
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
        checkout = self.floor.get_item("checkout")
        self.displays = {
            item.local_code: item for item in self.floor.items
            if item.price_minor is None and item.category in {"produce", "bread", "fridge", "stock"}
        }
        building.set_owner(owner)
        checkout.description = "营业厅内用 buy 商品ID 付款，商品自动放入背包。"

    @staticmethod
    def shop_store(building: Building) -> dict:
        """Export the placed sales floor, keeping map IDs independent of Shop's numeric IDs."""
        floor = building.get_room("sales_floor")
        floor.get_item("checkout")
        listings = []
        for item in floor.items:
            if item.price_minor is None:
                continue
            if item.owner != building.owner:
                raise ValueError(f"{item.id} 的店主与 {building.id} 不一致。")
            listings.append({"item": item.id, "title": item.name, "description": item.description or "",
                             "priceMinor": item.price_minor, "stock": item.stock})
        return {"name": building.name, "listings": listings}

    def add_product(self, product_id: str | None = None, name: str = "", *, display: str, price,
                    stock: int | None = None) -> Item:
        """Add a listing priced in dollars. Omit stock for unlimited supply."""
        if display not in self.displays:
            raise ValueError(f"当前布局没有陈列位 {display!r}，可选：{', '.join(self.displays)}。")
        if not name.strip() or (product_id is not None and (
            not product_id or "." in product_id or any(c.isspace() for c in product_id)
        )):
            raise ValueError("商品需要有效的本地 ID 和名称。")
        if any(product_id in (item.id, item.local_code) for item in self.floor.items):
            raise ValueError(f"营业厅已使用 ID {product_id!r}。")
        fixture = self.displays[display]
        product = fixture.add_item(id=product_id, name=name, price=price, count=stock,
                                   description=f"来自{self.building.name}的{fixture.name}。")
        fixture.description = f"{fixture.description}、{product.offer}" if fixture.description else product.offer
        return product
