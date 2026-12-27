"""Hospital buildings usable individually or as a group inside a mapped site."""

from pathlib import Path

from ...assets import BuildingAsset, read_object
from .._interior import InteriorPrefab


class Hospital(InteriorPrefab):
    TEMPLATE = Path(__file__).with_name("template.json")

    @classmethod
    def load(cls, *, wing="outpatient", **overrides) -> BuildingAsset:
        """Load a single hospital building for street generation."""
        buildings = read_object(cls.TEMPLATE)["buildings"]
        if not isinstance(wing, str) or wing not in buildings:
            raise ValueError(f"未知的医院楼栋 {wing!r}，可选：{', '.join(buildings)}。")
        spec = buildings[wing]
        spec.pop("building_type")
        spec.pop("levels")
        return cls._asset(spec, **overrides)

    def generate_rooms(self, *, wing="outpatient"):
        self._install(self.load(wing=wing))

    @classmethod
    def site_plan(cls, *, name, prefix=None):
        """Describe the footprints to place. Each wing furnishes its own rooms."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("医院需要非空名称。")
        if prefix is not None and not isinstance(prefix, str):
            raise TypeError("医院楼名前缀应为字符串。")
        prefix = name if prefix is None else prefix
        template = read_object(cls.TEMPLATE)
        for wing, spec in template["buildings"].items():
            spec["name"] = name if wing == "outpatient" else prefix + spec["name"]
            spec["size"] = [spec.pop("width"), spec.pop("depth")]
            spec["rooms"] = {"prefab": "hospital", "wing": wing}
        return template
