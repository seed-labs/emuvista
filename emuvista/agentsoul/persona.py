"""每位居民从宿主的 persona 配置创建一次，按需查询本人的资料和账号。"""


def _text(value):
    if isinstance(value, str):
        return value.strip() or None
    return None


def _identifier(account):
    return _text(account.get("username")) or _text(account.get("email"))


class Persona:
    """只读取宿主明确提供的字段，不保留原始配置、凭据或其他居民的资料。"""

    def __init__(self, profile: dict):
        if not isinstance(profile, dict):
            raise TypeError("persona 应为字典")
        self.id = _text(profile.get("id"))
        self.name = _text(profile.get("name"))
        self.background = _text(profile.get("background"))

        accounts = profile.get("accounts", {})
        if not isinstance(accounts, dict):
            raise TypeError("persona.accounts 应为字典")
        self._accounts: dict[tuple[str, str | None], str] = {}
        for source, entry in accounts.items():
            if not _text(source) or not isinstance(entry, dict):
                continue
            # 直接账号与按实例分列的账号都只取公开标识。
            if identifier := _identifier(entry):
                instance = _text(entry.get("instance"))
                if "instance" not in entry or instance:
                    self._accounts[source, instance] = identifier
                continue
            for instance, account in entry.items():
                if not _text(instance) or not isinstance(account, dict):
                    continue
                if "instance" in account and account["instance"] != instance:
                    continue
                if identifier := _identifier(account):
                    self._accounts[source, instance] = identifier

    def account(self, source: str, *, instance: str | None = None) -> str | None:
        """返回指定服务和实例的本人账号。找不到时不借用其他实例的账号。"""
        return self._accounts.get((source, instance))

    def is_self(self, source: str, identifier: str, *, instance: str | None = None) -> bool:
        """仅确认已知账号。未匹配时无法确定归属，不按显示姓名或正文猜测。"""
        mine = self.account(source, instance=instance)
        if not mine or not _text(identifier):
            return False
        if source == "social":
            # 服务返回 @用户名，宿主通常保存用户名。保留大小写和远端域名。
            return mine.removeprefix("@") == identifier.removeprefix("@")
        return mine == identifier
