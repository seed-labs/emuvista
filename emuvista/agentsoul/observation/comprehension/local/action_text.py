"""只解释确认过的工具尝试与诊断模板。没有回执不能证明操作成功或查询为空。"""

import re


QUERIES = {
    "social.notifications": "查看社交通知", "social.timeline": "查看社交动态",
    "social.hashtag": "查看话题帖子", "social.open": "查看帖子", "social.profile": "查看社交资料",
    "chat.read": "读取聊天消息", "chat.conversations": "查看聊天会话",
    "email.inbox": "查看收件箱", "email.read": "阅读邮件", "cloud.shared_with_me": "查看共享文件",
    "payment.transactions": "查看交易记录", "game.look": "观察周围环境",
    "schedule_list": "查看日程列表", "schedule_view": "查看日程",
}
_OPERATIONS = {
    **QUERIES, "chat.send": "发送聊天消息", "email.send": "发送邮件", "email.reply": "回复邮件",
    "social.post": "发布帖子", "social.like": "点赞", "social.boost": "转发帖子",
    "schedule_create": "创建日程", "schedule_edit": "修改日程", "game.command": "进行游戏操作",
    "cloud.upload": "上传文件", "cloud.download": "下载文件",
}


def attempt_text(tool):
    return "我尝试" + _OPERATIONS.get(tool, f"执行 {tool}")


def _diagnostic(body):
    """去掉标准调用栈的路径与行号，保留最终异常及其原因。混合输出原样保留。"""
    lines = body.splitlines()
    if (len(lines) >= 3 and lines[0] == "Traceback (most recent call last):"
            and lines[1].startswith('  File "') and all(s.startswith("  ") for s in lines[1:-1])
            and re.match(r"[\w.]+(?:Error|Exception): ", lines[-1])):
        return lines[-1]
    if len(lines) == 2 and lines[0].startswith("usage: ") and ": error: " in lines[1]:
        return lines[1]
    return body


def failure_text(source, body, details, tool=None):
    """只压缩与失败原因匹配的通用操作说明。权限、限制、期限等额外提示仍要显示。"""
    label = attempt_text(tool) + "，但操作失败" if tool else ("操作失败" if source == "unknown" else f"{source} 操作失败")
    if details == {"execution": "failed"}:
        return label + "。" + _diagnostic(body or "")
    if details.get("status") != "failed" or details.keys() - {"status", "hint"}:
        return None
    hint = details.get("hint")
    reason = body or ""
    if source in ("chat", "unknown") and body == "No friend matches this contact.":
        reason = "没有找到匹配的好友。"
        if hint == ("Check contacts. Use a remark, a nickname without a remark, or @username. "
                    "To meet someone new, use find and add_friend."):
            hint = None
    elif source in ("chat", "payment") and body == f"You are not signed in to {source.title()}.":
        reason = f"尚未登录 {source.title()}。"
        if source == "chat" and hint == "Use login with your chat username and password. Register first if you have no account.":
            hint = None
        if source == "payment" and isinstance(hint, str) and re.fullmatch(
                r"Run scripts/payment\.py login --email ADDRESS in the Payment Skill\. "
                r"Supply your password (?:on|\[redacted\]) stdin\.", hint):
            hint = None
    elif source == "cloud" and body == "Local file not found.":
        reason = "找不到本地文件。"
        if hint == "Choose a file on this device, such as ~/Documents/report.pdf.":
            hint = None
    if tool and reason and reason != body:
        text = attempt_text(tool) + "，但" + reason
    else:
        text = label + "。" + reason
    return text + (f" 提示：{hint}" if hint else "")
