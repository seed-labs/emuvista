from dataclasses import dataclass
from math import isfinite

from ..models.item import Item, validate_seats
from .catalog import load_record


@dataclass
class ItemAsset:
    name: str
    count: int
    radius: float  # reserved ground radius in map units
    pickable: bool = False
    asset_path: str | None = None
    description: str | None = None
    seats: int = 0
    id: str | None = None
    type: str | None = None

    def create(self, **overrides) -> Item:
        fields = {
            "id": self.id,
            "name": self.name,
            "pickable": self.pickable,
            "seats": self.seats,
            "type": self.type,
            "asset_path": self.asset_path,
            "description": self.description,
        }
        if not self.seats and self.type in ("chair", "bench"):
            fields.pop("seats")  # Use the model's default capacity unless overridden.
        fields.update(overrides)
        return Item.create(**fields)

    @classmethod
    def load(cls, key: str, *, count: int = 1, **overrides) -> "ItemAsset":
        fields = load_record("items", key)
        try:
            return cls(**{"id": key, **fields, **overrides, "count": count})
        except (TypeError, ValueError) as exc:
            raise ValueError(f"物品素材 {key!r} 配置无效：{exc}") from exc

    def __post_init__(self):
        validate_seats(self.seats)
        if type(self.count) is not int or self.count < 0:
            raise ValueError("物品数量必须是非负整数。")
        if not isfinite(self.radius) or self.radius <= 0:
            raise ValueError("物品占地半径必须是正的有限数值。")
