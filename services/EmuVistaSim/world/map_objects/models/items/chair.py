"""Seats share capacity in the world, while each placed item supplies its own sit command."""

from dataclasses import dataclass

from ..action import ActionResult
from ..item import Item


@dataclass
class Chair(Item):
    seats: int = 1
    type: str | None = "chair"

    @staticmethod
    def register(seat: Item):
        seat.action("sit", before_walk=Chair.seat_obstacle)(Chair.sit)

    @staticmethod
    def seat_obstacle(player, seat, world) -> ActionResult | None:
        if world.seat_for(player) is seat:
            return ActionResult("unchanged", f"你已经坐在{seat.name}上。")
        if len(world.occupants(seat)) >= seat.seats:
            return ActionResult("denied", f"{seat.name}的座位已满。")
        return None

    @staticmethod
    def sit(player, seat, world) -> ActionResult:
        # A room template can be cloned. Always use the actual target passed by the dispatcher.
        obstacle = Chair.seat_obstacle(player, seat, world)
        if obstacle:
            return obstacle
        if not world.try_take_seat(player, seat):
            return ActionResult("denied", f"{seat.name}的座位已满。")
        return ActionResult("completed", f"你在{seat.name}上坐下了。可用 stand 起身。")
