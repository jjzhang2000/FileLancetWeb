"""界面文案的双语消息。

后端的结构树说明、节点名、提示与错误都写在适配器里，既要在中文界面显示
中文，也要在英文界面显示英文。这里的做法是**同一条消息同时产出中英两份**：

- 每个模块定义自己的 ``Catalog``（中文模板 → 英文模板），在产生文案的地方
  调用 ``_M("{} 个顶层记录块", count)`` 得到一个 ``Msg``；
- 节点序列化时由 ``split()`` 拆成 ``description`` / ``description_en`` 两个
  字段一起下发，前端按当前界面语言取值，不需要后端感知请求语言
  （解析层仍是无状态纯函数，也没有任何 contextvars / Accept-Language 耦合）；
- 未登记翻译的模板英文回退中文，界面不会出现空缺，测试 ``test_i18n.py``
  会检查是否有漏译。

模板使用 ``str.format`` 的位置参数语法（``{}`` / ``{:,}``），中英两份模板
共用同一组参数。
"""

from __future__ import annotations

from typing import Iterable, Sequence

# 一段文本：中英成对；英文为空表示「未翻译」，取值时回退中文
Pair = tuple[str, str]


class Msg:
    """可拼接的双语消息：``+`` 连接多段，字面量按原样进中英两份。"""

    __slots__ = ("parts",)

    def __init__(self, parts: Iterable[Pair]) -> None:
        self.parts: tuple[Pair, ...] = tuple(parts)

    def __add__(self, other: object) -> "Msg":
        return Msg(self.parts + _parts_of(other))

    def __radd__(self, other: object) -> "Msg":
        return Msg(_parts_of(other) + self.parts)

    def __bool__(self) -> bool:
        return bool(self.zh)

    def __str__(self) -> str:
        return self.zh

    @property
    def zh(self) -> str:
        return "".join(zh for zh, _en in self.parts)

    @property
    def en(self) -> str:
        """英文：未翻译的片段回退中文，绝不返回空串（有中文时有值）。"""
        return "".join(en or zh for zh, en in self.parts)


def _parts_of(value: object) -> tuple[Pair, ...]:
    if isinstance(value, Msg):
        return value.parts
    if value is None:
        return ()
    text = str(value)
    # 纯标识符/数据（ASCII）本身就是双语，直接同时作为中英两份
    return ((text, text),)


def split(value: object) -> tuple[str, str]:
    """把 Msg / 字符串拆成 (中文, 英文)；纯字符串的英文为空（由前端回退）。"""
    if isinstance(value, Msg):
        return value.zh, value.en
    text = "" if value is None else str(value)
    return text, ""


def join(separator: str, *parts: Sequence[object]) -> Msg:
    """用固定分隔符拼接多段（分隔符本身中英一致），空片段不产生多余分隔符。"""
    message = Msg(())
    emitted = False
    for part in parts:
        if not part:
            continue
        if emitted:
            message = message + separator
        message = message + part
        emitted = True
    return message


class Catalog:
    """一个模块的文案表：中文模板 → 英文模板。"""

    def __init__(self, table: dict[str, str]) -> None:
        self.table = table

    def __call__(self, template: str, *params: object) -> Msg:
        english = self.table.get(template, "")
        return Msg(((self._fill(template, params), self._fill(english, params)),))

    def missing(self) -> list[str]:
        """本表登记但仍为空的条目（供测试检查）。"""
        return [key for key, value in self.table.items() if not value]

    @staticmethod
    def _fill(template: str, params: Sequence[object]) -> str:
        if not template:
            return ""
        if not params:
            return template
        try:
            return template.format(*params)
        except (IndexError, KeyError, ValueError):
            # 模板与参数不匹配时宁可原样输出，也不让整棵树解析失败
            return template


class MessageError(ValueError):
    """带双语消息的 ValueError：路由据此组装 ``{code, message, message_en, params}``。

    消息可以是 ``Msg``（中英各一份）或普通字符串（英文留空，前端回退中文）。
    """

    def __init__(
        self,
        message: object,
        code: str = "",
        params: Sequence[object] | None = None,
    ) -> None:
        text, text_en = split(message)
        super().__init__(text)
        self.message = text
        self.message_en = text_en
        self.code = code
        self.params = list(params or [])
