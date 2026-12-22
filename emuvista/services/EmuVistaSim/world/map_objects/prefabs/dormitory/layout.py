"""Virtual rooms use building-local room IDs and map-wide furniture IDs."""

from random import Random

from ...models.item import Item
from ...models.room import Room


def bedroom(building_id, number, beds, template, seed):
    rng = Random(f"{seed}:{building_id}:{number}")
    room = Room(id=number, name=f"{number}寝室",
                description=f"{number[:-2]}楼的{beds}人寝室。{rng.choice(template['layouts'])}")
    prefix = f"{building_id}.{number}"
    for i in range(1, beds + 1):
        for spec in template["bedspace"]:
            fields = {**spec, "id": f"{prefix}.{spec['type']}_{i}", "name": f"{i}号{spec['name']}"}
            room.add_item(Item.create(**fields))
    for spec in template["shared"]:
        room.add_item(Item.create(id=f"{prefix}.{spec['type']}", **spec))
    return room
