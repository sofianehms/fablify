"""Read the subset of YAML used in skill and agent frontmatter."""

import re


_FIELD = re.compile(r"([\w-]+):(?:[ \t]+(.*))?")


def _scalar(value):
    value = value.strip()
    if len(value) >= 2 and value[0] in "\"'" and value[0] == value[-1]:
        return value[1:-1]
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    return value


def parse_frontmatter(text):
    """Return fields and the remaining body, preserving the body's whitespace."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return {}, text

    fields = {}
    list_key = None
    for index, line in enumerate(lines[1:], start=1):
        line = line.rstrip("\r\n")
        if line == "---":
            return fields, "".join(lines[index + 1:])
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        item = re.fullmatch(r"[ \t]*-[ \t]+(.+)", line)
        if item and list_key is not None:
            fields[list_key].append(_scalar(item[1]))
            continue
        field = _FIELD.fullmatch(line)
        if not field:
            raise ValueError(f"Unsupported frontmatter syntax on line {index + 1}")
        key, value = field.groups()
        value = (value or "").strip()
        list_key = None
        if not value:
            fields[key] = []
            list_key = key
        elif value.startswith("[") and value.endswith("]"):
            items = value[1:-1].strip()
            fields[key] = [_scalar(item) for item in items.split(",")] if items else []
        else:
            fields[key] = _scalar(value)

    raise ValueError("Missing closing frontmatter delimiter")
