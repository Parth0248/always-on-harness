from dataclasses import dataclass
import re


class Invalid(ValueError):
    """A request or plan failed the harness's input contract."""


class Conflict(ValueError):
    """A request conflicts with current durable state."""


def string(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Invalid(f"{label} must contain 1–{limit} characters.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise Invalid(f"{label} must contain valid Unicode.") from error
    return value.strip()


def integer(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise Invalid(f"{label} must be an integer between {minimum} and {maximum}.")
    return value


@dataclass(frozen=True)
class Export:
    filename: str
    content: str


@dataclass(frozen=True)
class Plan:
    reply: str
    export: Export | None = None


def validate_plan(raw):
    if not isinstance(raw, dict) or set(raw) != {"reply", "export"}:
        raise Invalid("Runner must return reply and export.")
    reply = string(raw["reply"], "Reply", 4000)
    item = raw["export"]
    if item is None:
        return Plan(reply)
    if not isinstance(item, dict) or set(item) != {"filename", "content"}:
        raise Invalid("Export must contain filename and content.")
    filename = string(item["filename"], "Filename", 52)
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,47}[.]md", filename):
        raise Invalid("Export needs a lowercase Markdown filename.")
    return Plan(reply, Export(filename, string(item["content"], "Export content", 12000)))


PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "export": {"anyOf": [
            {"type": "null"},
            {
                "type": "object",
                "properties": {"filename": {"type": "string"}, "content": {"type": "string"}},
                "required": ["filename", "content"],
                "additionalProperties": False,
            },
        ]},
    },
    "required": ["reply", "export"],
    "additionalProperties": False,
}
