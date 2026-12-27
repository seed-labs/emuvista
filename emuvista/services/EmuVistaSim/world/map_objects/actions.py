from collections.abc import Callable
from typing import TYPE_CHECKING, NamedTuple
from uuid import uuid4

if TYPE_CHECKING:
    from ..world_map import WorldMap
    from .item import Item
    from .players.player import Player

BUILTIN_COMMANDS = frozenset(
    ["look", "rooms", "move", "stop", "enter", "exit", "inspect", "get", "stand", "inventory", "buy", "eat",
     "wake", "status", "say", "listen", "attend", "leave_activity"]
)


class ActionResult(NamedTuple):
    status: str
    result: str
    physical_event: dict | None = None

    @classmethod
    def physical(cls, result: str, kind: str, **data):
        # A stored arrival result keeps its original ID on repeated status queries.
        return cls("completed", result, {"event_id": uuid4().hex, "type": kind, **data})


Handler = Callable[["Player", "Item", "WorldMap"], ActionResult | str]
BeforeWalk = Callable[["Player", "Item", "WorldMap"], ActionResult | None]


class ItemAction(NamedTuple):
    handler: Handler
    before_walk: BeforeWalk | None


class ItemActions:
    """Per-instance bindings. Python handlers never enter the map's serialized fields."""

    name: str
    _actions: dict[str, ItemAction] | None = None

    def action(self, name: str, *, before_walk: BeforeWalk | None = None) -> Callable[[Handler], Handler]:
        """Bind a trusted Python callback to this object for the current game session."""
        name = name.lower()
        if not name.isidentifier() or name in BUILTIN_COMMANDS:
            raise ValueError(f"不可用的自定义动作名称 {name!r}。")

        def register(handler: Handler) -> Handler:
            if name in (self._actions or {}):
                raise ValueError(f"{self.id} 已注册动作 {name!r}。")
            self._actions = {**(self._actions or {}), name: ItemAction(handler, before_walk)}
            return handler

        return register

    def handler(self, name: str) -> Handler | None:
        action = (self._actions or {}).get(name)
        return action.handler if action else None

    def approach_obstacle(self, name, player, world) -> ActionResult | None:
        action = (self._actions or {}).get(name)
        if action and action.before_walk:
            return action.before_walk(player, self, world)
        return None

    def action_commands(self, target=None) -> list[str]:
        return [f"{verb} {target or self.name}" for verb in self._actions or ()]

    def action_help(self, target=None) -> str:
        commands = self.action_commands(target)
        return " 可用动作：" + "、".join(commands) if commands else ""
