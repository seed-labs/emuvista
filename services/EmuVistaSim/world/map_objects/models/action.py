from collections.abc import Callable
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from ...world_map import WorldMap
    from .item import Item
    from .player import Player

BUILTIN_COMMANDS = frozenset(
    ["look", "move", "enter", "exit", "inspect", "get", "sit", "stand", "inventory", "buy", "buy_online", "status", "say", "listen"]
)


class ActionResult(NamedTuple):
    status: str
    result: str


Handler = Callable[["Player", "Item", "WorldMap"], ActionResult | str]


class ItemActions:
    """Per-instance bindings. Python handlers never enter the map's serialized fields."""

    id: str
    _actions: dict[str, Handler] | None = None

    def action(self, name: str) -> Callable[[Handler], Handler]:
        """Bind a trusted Python callback to this object for the current game session."""
        name = name.lower()
        if not name.isidentifier() or name in BUILTIN_COMMANDS:
            raise ValueError(f"不可用的自定义动作名称 {name!r}。")

        def register(handler: Handler) -> Handler:
            if name in (self._actions or {}):
                raise ValueError(f"{self.id} 已注册动作 {name!r}。")
            self._actions = {**(self._actions or {}), name: handler}
            return handler

        return register

    def handler(self, name: str) -> Handler | None:
        return (self._actions or {}).get(name)

    def action_commands(self) -> list[str]:
        return [f"{verb} {self.id}" for verb in self._actions or ()]

    def action_help(self) -> str:
        commands = self.action_commands()
        return " 可用动作：" + "、".join(commands) if commands else ""
