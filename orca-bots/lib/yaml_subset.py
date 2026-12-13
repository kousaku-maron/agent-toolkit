"""A YAML subset parser for bot configs. Python standard library only."""
import json
import re


class YamlError(Exception):
    pass


def _strip_comment(text, lineno):
    """Drops an unquoted `#` comment that starts the line or follows whitespace."""
    quote = None
    for i, c in enumerate(text):
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'" and (i == 0 or text[i - 1] in " \t:-"):
            quote = c
        elif c == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
    if quote:
        raise YamlError(f"line {lineno}: unclosed quote")
    return text.rstrip()


def _scalar(text, lineno):
    if not text:
        return None
    if text[0] == '"':
        if len(text) < 2 or text[-1] != '"':
            raise YamlError(f"line {lineno}: text after a closing quote")
        try:
            return json.loads(text)
        except ValueError:
            raise YamlError(f"line {lineno}: bad double-quoted string") from None
    if text[0] == "'":
        if len(text) < 2 or text[-1] != "'":
            raise YamlError(f"line {lineno}: text after a closing quote")
        return text[1:-1].replace("''", "'")
    return text


def parse_yaml(text):
    """Parses nested mappings, `- scalar` lists, quoted and bare scalars (all strings), and comments."""
    lines = []
    for n, raw in enumerate(text.splitlines(), 1):
        body = _strip_comment(raw, n)
        if not body.strip():
            continue
        indent = len(body) - len(body.lstrip(" "))
        if body[indent] == "\t":
            raise YamlError(f"line {n}: indent with spaces, not tabs")
        lines.append((n, indent, body[indent:]))

    def is_item(content):
        return content == "-" or content.startswith("- ")

    def block(i, indent):
        n, _, content = lines[i]
        if is_item(content):
            items = []
            while i < len(lines) and lines[i][1] == indent and is_item(lines[i][2]):
                n, _, content = lines[i]
                value = content[1:].strip()
                if value.endswith(":") or re.match(r"^[^\"'][^:]*:\s", value):
                    raise YamlError(f"line {n}: list items must be scalars")
                items.append(_scalar(value, n))
                i += 1
            return items, i
        mapping = {}
        while i < len(lines) and lines[i][1] == indent:
            n, _, content = lines[i]
            if is_item(content):
                raise YamlError(f"line {n}: a list item where a key was expected")
            m = re.match(r"^([^\"'#:][^:]*):(?:\s+(.*))?$", content)
            if not m:
                raise YamlError(f"line {n}: expected 'key: value'")
            key, rest = m.group(1).strip(), (m.group(2) or "").strip()
            if key in mapping:
                raise YamlError(f"line {n}: duplicate key {key!r}")
            i += 1
            if rest:
                mapping[key] = _scalar(rest, n)
            elif i < len(lines) and lines[i][1] > indent:
                mapping[key], i = block(i, lines[i][1])
            else:
                mapping[key] = None
        if i < len(lines) and lines[i][1] > indent:
            raise YamlError(f"line {lines[i][0]}: unexpected indentation")
        return mapping, i

    if not lines:
        return {}
    if lines[0][1] != 0:
        raise YamlError(f"line {lines[0][0]}: unexpected indentation")
    value, i = block(0, 0)
    if i < len(lines):
        raise YamlError(f"line {lines[i][0]}: unexpected indentation")
    if not isinstance(value, dict):
        raise YamlError("the top level must be a mapping")
    return value
