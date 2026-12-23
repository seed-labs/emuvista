"""Furnish an existing building without changing its exterior or the map schema."""

import re
from collections import defaultdict
from pathlib import Path

from ...assets.catalog import read_object
from ...models.building import Building
from ...models.item import Item
from ...models.room import Room
from .layout import bedroom


class Dormitory:
    def __init__(self, building: Building):
        self.building = building
        self.template = read_object(Path(__file__).with_name("template.json"))

    def generate_rooms(self, *, rooms_per_floor, beds_per_room, seed=0):
        levels = (self.building.building_profile or {}).get("levels")
        if (not isinstance(rooms_per_floor, (list, tuple)) or not rooms_per_floor
                or (levels is not None and len(rooms_per_floor) != levels)
                or any(type(n) is not int or not 0 <= n <= 99 for n in rooms_per_floor)
                or not any(rooms_per_floor)):
            raise ValueError(f"{self.building.name} 的楼层数或各层寝室数无效。")
        if type(beds_per_room) is not int or not 1 <= beds_per_room <= 16:
            raise ValueError("每间寝室需要 1 至 16 个床位。")
        for floor, count in enumerate(rooms_per_floor, 1):
            for index in range(1, count + 1):
                number = f"{floor}{index:02d}"
                self.building.add_room(bedroom(self.building.id, number, beds_per_room, self.template, seed))

    def add_room(self, name, *, floor):
        levels = (self.building.building_profile or {}).get("levels")
        if type(floor) is not int or floor < 1 or (levels is not None and floor > levels):
            raise ValueError(f"{name} 的楼层无效。")
        if name not in self.template["common"]:
            raise ValueError(f"没有公共房间模板：{name}")
        room = Room(id=f"{floor}F.{name}", name=name, description=f"{floor}楼的{name}。")
        for spec in self.template["common"][name]:
            room.add_item(Item.create(id=f"{self.building.id}.{room.id}.{spec['type']}", **spec))
        return self.building.add_room(room)

    def get_room(self, number):
        return self.building.get_room(str(number))

    def assign(self, number, resident, *, bed):
        room = self.get_room(number)
        if type(bed) is not int or bed < 1 or not resident or resident == "public":
            raise ValueError("需要有效的居民和床位。")
        furniture = [room.get_item(f"{spec['type']}_{bed}") for spec in self.template["bedspace"]]
        if any(item.owner != "public" for item in furniture):
            raise ValueError(f"{room.name} 的 {bed} 号床位已分配。")
        if any(item.type == "bed" and item.owner == resident for r in self.building.rooms for item in r.items):
            raise ValueError(f"{resident} 已有床位。")
        for item in furniture:
            item.owner = resident

    @staticmethod
    def directory(building):
        """Compact only the known room numbering scheme. Keep arbitrary IDs visible."""
        floors = defaultdict(list)
        bedrooms = defaultdict(list)
        for room in building.rooms:
            if re.fullmatch(r"[1-9][0-9]{2,5}", room.id) and room.name == room.id + "寝室":
                bedrooms[int(room.id[:-2])].append(int(room.id))
            elif re.fullmatch(r"[1-9][0-9]{0,3}F\..+", room.id) and room.id.split(".", 1)[1] == room.name:
                floors[int(room.id.split("F.")[0])].append(room.name)
            else:
                return building.room_list()
        for floor, numbers in bedrooms.items():
            numbers.sort()
            if len(numbers) > 1 and numbers[-1] - numbers[0] + 1 == len(numbers):
                floors[floor].append(f"{numbers[0]}～{numbers[-1]}")
            else:
                floors[floor].extend(map(str, numbers))
        lines = [f"{len(building.rooms)} 个房间"]
        for floor, names in sorted(floors.items()):
            lines.append(f"{floor}楼：" + "、".join(names))
        return "\n".join(lines)
