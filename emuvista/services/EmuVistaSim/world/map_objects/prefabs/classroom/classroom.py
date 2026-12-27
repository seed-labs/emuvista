"""Furnish a teaching building or add an individual virtual classroom."""

from pathlib import Path

from ...assets import read_object
from ...item import Item
from ...places.building import Building
from ...places.room import Room
from ..items import Chair
from .podium import Podium


class Classroom:
    INSTRUCTIONS = (
        "用 teach 讲台 开课，授课人可用 write 黑板 内容 写板书。"
        "开课后，选空座坐下（例如 sit 座位01），再用 attend 听课。用 leave_activity 结束。"
    )
    ROOM_FIELDS = frozenset({"name", "description", "seats", "teacher", "equipment"})
    PLAN_FIELDS = frozenset({"rooms_per_floor", "rooms", "seats", "teacher"})

    def __init__(self, building: Building):
        self.building = building
        self.template = read_object(Path(__file__).with_name("template.json"))
        if unknown := self.template.keys() - self.PLAN_FIELDS:
            raise ValueError(f"教学楼模板含有未知字段：{', '.join(sorted(unknown))}")

    def room_plans(self, *, rooms_per_floor=None, rooms=None, seats=None, teacher=None):
        """Use the template for every floor, a list of floor counts, or explicit rooms."""
        levels = (self.building.building_profile or {}).get("levels")
        if rooms_per_floor is None and rooms is None:
            rooms_per_floor = self.template.get("rooms_per_floor", ())
            rooms = self.template.get("rooms")
        elif rooms_per_floor is None:
            rooms_per_floor = ()
        if type(rooms_per_floor) is int:
            rooms_per_floor = [rooms_per_floor] * (levels or 1)
        if (not isinstance(rooms_per_floor, (list, tuple))
                or (levels is not None and len(rooms_per_floor) > levels)
                or any(type(n) is not int or not 0 <= n <= 99 for n in rooms_per_floor)):
            raise ValueError("每层可生成 0 至 99 间教室，楼层数不能超过建筑层数。")
        plans = {
            f"{floor}{index:02d}": {}
            for floor, count in enumerate(rooms_per_floor, 1)
            for index in range(1, count + 1)
        }
        if rooms is not None:
            if not isinstance(rooms, dict):
                raise ValueError("rooms 需要按房号指定教室配置。")
            plans.update(rooms)
        if not plans:
            raise ValueError("请用 rooms_per_floor 或 rooms 指定至少一间教室。")
        defaults = {}
        if seats is not None:
            defaults["seats"] = seats
        if teacher is not None:
            defaults["teacher"] = teacher
        for number, options in plans.items():
            if not isinstance(number, str) or not number or any(c.isspace() for c in number):
                raise ValueError(f"教室房号无效：{number!r}")
            if not isinstance(options, dict) or options.keys() - self.ROOM_FIELDS:
                raise ValueError(f"{number} 的教室配置只能包含 name、description、seats、teacher 和 equipment。")
            if None in options.values():
                raise ValueError(f"{number} 的教室配置不能包含 null，请省略无需调整的字段。")
            yield number, {**defaults, **options}

    @staticmethod
    def is_classroom(room):
        return any(isinstance(item, Podium) for item in room.items)

    def generate_rooms(self, *, rooms_per_floor=None, rooms=None, seats=None, teacher=None):
        for number, options in self.room_plans(rooms_per_floor=rooms_per_floor, rooms=rooms,
                                               seats=seats, teacher=teacher):
            try:
                self.add_room(number, **options)
            except ValueError as exc:
                raise ValueError(f"{number}：{exc}") from exc

    def add_room(self, number, *, seats=None, teacher=None, name=None, description=None, equipment=None) -> Room:
        prefix = f"{self.building.id}.{number}"
        room = Room(id=str(number), name=f"{number}教室", description=self.INSTRUCTIONS, items=[
            Podium(id=f"{prefix}.podium", name="讲台"),
            Item(id=f"{prefix}.blackboard", name="黑板", type="blackboard",
                 description="授课人用 write 黑板 内容 更新板书。用 status 查看板书。"),
        ])
        self._configure(room, name=name, description=description, equipment=equipment,
                        seats=self.template["seats"] if seats is None else seats,
                        teacher=self.template["teacher"] if teacher is None else teacher)
        return self.building.add_room(room)

    def update_room(self, number, **options) -> Room:
        """Edit an existing classroom without replacing the room or unrelated fixtures."""
        room = self.building.get_room(str(number))
        self._configure(room, **options)
        return room

    def _configure(self, room, *, name=None, description=None, teacher=None, seats=None, equipment=None):
        podiums = [item for item in room.items if isinstance(item, Podium)]
        if room.kind != "virtual" or len(podiums) != 1:
            raise ValueError(f"{room.id} 需要是有一个讲台的虚拟教室。")
        if seats is not None and (type(seats) is not int or seats < 1):
            raise ValueError("教室座位数必须是正整数。")
        if teacher is not None and (not isinstance(teacher, str) or not teacher.strip()):
            raise ValueError("请指定授课人姓名或 public。")
        if name is not None and (not isinstance(name, str) or not name.strip()):
            raise ValueError("教室名称不能为空。")
        if description is not None and not isinstance(description, str):
            raise ValueError("教室描述应为文本。")
        if equipment is not None and (not isinstance(equipment, list)
                or any(not isinstance(label, str) or not label.strip() for label in equipment)):
            raise ValueError("equipment 应为教学设备名称列表。")

        if name is not None:
            room.name = name
        if description is not None:
            room.description = (description + "\n" if description else "") + self.INSTRUCTIONS
        if teacher is not None:
            podiums[0].owner = teacher
        if seats is not None:
            self._resize(room, seats)
        for label in equipment or ():
            if not any(item.name == label for item in room.items):
                room.add_item(Item(id=f"{self.building.id}.{room.id}.equipment", name=label, type="equipment"))

    def _resize(self, room, seats):
        # Only the numbered student chairs belong to the prefab's seat count.
        numbered = {}
        for item in room.items:
            if isinstance(item, Chair) and item.local_code.startswith("seat_"):
                index = item.local_code[5:]
                if index.isdecimal():
                    numbered[int(index)] = item
        for index, chair in numbered.items():
            if index > seats:
                room.remove_item(chair.id)
        for index in range(1, seats + 1):
            if index not in numbered:
                code = f"seat_{index}"
                chair = room.add_item(Chair(id=f"{self.building.id}.{room.id}.{code}", name=f"座位{index:02d}"))
                if chair.local_code != code:
                    chair.code = code
