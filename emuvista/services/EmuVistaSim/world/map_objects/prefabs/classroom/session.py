"""A live class shared by the teacher and the seated audience."""

from ...actions import ActionResult
from ...session import Activity
from ..items import Chair


class ClassSession(Activity):
    def __init__(self, room, teacher):
        super().__init__(room, teacher, "class", "授课", "听课")
        self.board = ""

    def describe(self):
        students = "、".join(p.name for p in self.members) or "暂无"
        board = f"\n板书：{self.board}" if self.board else ""
        return f"{self.leader.name}正在授课。听课学生（{len(self.members)}）：{students}。{board}"

    def action_for(self, player):
        return "teaching" if self.leader is player else "attending"

    @staticmethod
    def attend(player, world):
        room = player.current_room(world)
        session = world.activities.in_room(room)
        if not isinstance(session, ClassSession):
            return ActionResult("denied", "当前地点没有正在进行的课。")
        if session.leader is player:
            return ActionResult("denied", "你正在授课，不能同时听课。")
        if player.state.session is session:
            return ActionResult("unchanged", "你已经在听课了。")
        seat = player.state.seat
        if not seat or seat._room is not room or not isinstance(seat, Chair):
            return ActionResult("denied", "请先在教室里用 sit 坐下。")
        if not world.activities.join(player, session):
            return ActionResult("denied", "当前无法加入课堂。")
        return ActionResult("completed", f"开始听{session.leader.name}讲课。用 leave_activity 退出听课。")

    @staticmethod
    def write(player, world, text):
        session = player.state.session
        if not isinstance(session, ClassSession) or session.leader is not player:
            return ActionResult("denied", "只有本节课的授课人可以写板书。")
        if not text or not text.isprintable() or len(text) > 200:
            return ActionResult("denied", "用法：write 黑板 内容（单行，最多 200 个字符）。")
        session.board = text
        return ActionResult("completed", f"板书已更新：{text}")
