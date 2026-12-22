"""文本线索（Text）提取可直接比较的字词、编号和借贷方向。

核心问题
    订单 Ａ１０１ 和 A101 能否对上？“我借给 Bob”和“Bob 借给我”又有什么区别？

模块作用
    记忆检索用这些函数找候选，events.py 用它们核对摘要和排查分组冲突。
    四个函数都可以单独调用。它们保留原文，把提取出的线索作为返回值交给调用方。


一、输入示例

    order = "订单 Ａ１０１"
    bare = "A101"
    title = "点心采购"
    outgoing = "我借给 Bob 20 元。"
    incoming = "Bob 借给我 20 元。"


二、方法与处理流程

    keywords(text) 提取用于匹配的词
        ├── normalize() 用 NFKC 统一全角等写法，再用 casefold() 统一大小写
        └── 连续中文按相邻两个字滑动取词，字母数字组成的编号可以整体保留

    identifiers(text, labeled_only=False) 返回按类型分组的编号集合
        ├── normalize() 后，优先找带“订单”“账户”等标签且含数字的标识
        └── 没找到带标签的编号且允许省略标签时，尝试识别短代码，放入 id 组

    loan_role(text) 判断叙述者的借贷角色
        ├── 遇到代码识别的引号，或两个方向同时命中、都未命中 → 返回 None
        └── 只命中一个方向 → 返回 lender（出借人）或 borrower（借入人）


三、输出示例

    normalize(order) → "订单 a101"
    keywords(order) → ["订单", "a101"]
    keywords(title) → ["点心", "心采", "采购"]

    identifiers(order) → {"order": {"a101"}}
    identifiers(bare) → {"id": {"a101"}}
    identifiers(bare, labeled_only=True) → {}
    identifiers("账户 1234，预算 20 元") → {"account": {"1234"}}

    loan_role(outgoing) → "lender"
    loan_role(incoming) → "borrower"
    loan_role("Bob 说“我借给他 20 元”。") → None


四、关键设计说明

    为什么关键词里有“心采”？
        这里按相邻字提取检索线索，不做中文词义判断。两个文本命中相同片段，仍可能讲不同的事。
        编号和方向也只作线索。None 表示规则未判定方向，函数自身不会调用模型。
"""

import re
import unicodedata


def normalize(text):
    """统一检索用的字符形式和大小写，原始消息保持不变。"""
    return unicodedata.normalize("NFKC", text).casefold()


_TOKEN = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+(?:[.@_+:/-][a-z0-9]+)*|[^\W_]+")
_NUMBER = re.compile(r"\d+(?:[.:/-]\d+)*")
_CODE = re.compile(r"[a-z]{1,12}[-_]?\d{2,}(?:[-_][a-z0-9]+)*")
ID_KINDS = {"订单": "order", "单号": "order", "order": "order", "流水": "transaction",
          "账户": "account", "账号": "account", "工单": "ticket", "ticket": "ticket",
          "快递": "shipment", "票据": "receipt", "编号": "id"}
_LABEL = re.compile(r"(订单|流水|工单|账户|账号|票据|快递|单号|编号|\border\b|\bticket\b)"
                    r"(?:编号|号码|号|[ ]*id)?\s*[:#]?\s*([a-z0-9]+(?:[-_][a-z0-9]+)*)"
                    r"(?![a-z0-9_-]|\s*(?:元|块|万|美元|人民币|[.:]\d))")


def keywords(text):
    """按原顺序返回匹配片段，保留重复项。连续中文每次取相邻两个字。"""
    tokens = []
    for word in _TOKEN.findall(normalize(text)):
        if len(word) > 1 and "\u3400" <= word[0] <= "\u9fff":
            tokens.extend(word[i:i+2] for i in range(len(word) - 1))
        else:
            tokens.append(word)
    return tokens


def identifiers(text, *, labeled_only=False):
    """按类型返回编号集合。纯数字需明确标签，labeled_only=True 时跳过无标签短码。"""
    text = normalize(text)
    keys = {}
    for label, value in _LABEL.findall(text):
        if any(c.isdigit() for c in value):
            keys.setdefault(ID_KINDS[label], set()).add(value)
    if not keys and not labeled_only:
        parts = _TOKEN.findall(text)
        # 自然语言中的短编号可以省略标签。长英文词加数字也可能只是产品名称。
        codes = {k for k in parts if _CODE.fullmatch(k) and
                 (len(parts) == 1 or re.match(r"[a-z]{1,3}\d|[a-z]+[-_]", k))}
        if codes:
            keys["id"] = codes
    return keys


def loan_role(text):
    """从第一人称表述识别出借人或借入人。遇指定引号或方向不唯一时返回 None。"""
    if any(c in text for c in '“”"「」'):
        return None
    phrase = re.sub(r"\s+", "", text)
    lender = re.search(r"(?:向我|找我|跟我)借|我(?:曾经|曾|又)?借给", phrase)
    borrower = re.search(r"借给我|我(?:曾经|曾|又)?(?:向|找|跟)[\w·]{1,12}?借", phrase)
    if bool(lender) == bool(borrower):
        return None
    return "lender" if lender else "borrower"
