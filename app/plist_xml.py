"""Small pure-Python XML plist reader.

Why not plistlib?  The XML backend of plistlib depends on pyexpat, which is a
native extension.  A tiny, self-contained parser keeps the app portable and
lets the test-suite run on any Python build.  Binary plists still use plistlib.
"""

from __future__ import annotations

import base64
import html
import re
from datetime import datetime
from typing import Any

_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_PI_RE = re.compile(r"<\?.*?\?>", re.S)
_DOCTYPE_RE = re.compile(r"<!DOCTYPE[^>]*>", re.S)
_TOKEN_RE = re.compile(r"<\s*(/?)\s*([A-Za-z][A-Za-z0-9_]*)([^>]*?)(/?)\s*>", re.S)


class PlistError(ValueError):
    pass


class _Parser:
    def __init__(self, text: str):
        clean = _COMMENT_RE.sub("", text)
        clean = _PI_RE.sub("", clean)
        clean = _DOCTYPE_RE.sub("", clean)
        self.text = clean
        self.tokens = list(_TOKEN_RE.finditer(clean))
        self.index = 0

    def _peek(self):
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def _open(self, match):
        return match.group(1) == "" and match.group(4) == ""

    def _self_closing(self, match) -> bool:
        return match.group(4) == "/"

    def _expect_open(self, expected: str | None = None):
        match = self._peek()
        if match is None or match.group(1) == "/":
            raise PlistError("Unexpected end of plist")
        tag = match.group(2).lower()
        if expected is not None and tag != expected:
            raise PlistError(f"Expected <{expected}>, got <{tag}>")
        self.index += 1
        return match, tag

    def _consume_close(self, expected: str):
        match = self._peek()
        if match is None or match.group(1) != "/" or match.group(2).lower() != expected:
            raise PlistError(f"Expected </{expected}>")
        self.index += 1

    def _scalar_text(self, match, tag: str) -> str:
        if self._self_closing(match):
            return ""
        close = self._peek()
        if close is None or close.group(1) != "/" or close.group(2).lower() != tag:
            raise PlistError(f"Expected </{tag}>")
        text = self.text[match.end():close.start()]
        self.index += 1
        return html.unescape(text)

    def parse_value(self) -> Any:
        match, tag = self._expect_open()
        if tag == "dict":
            if self._self_closing(match):
                return {}
            result: dict[str, Any] = {}
            while True:
                nxt = self._peek()
                if nxt is None:
                    raise PlistError("Unterminated <dict>")
                if nxt.group(1) == "/" and nxt.group(2).lower() == "dict":
                    self.index += 1
                    return result
                key_match, key_tag = self._expect_open()
                if key_tag != "key":
                    raise PlistError(f"Expected <key>, got <{key_tag}>")
                key = self._scalar_text(key_match, "key")
                result[key] = self.parse_value()
        if tag == "array":
            if self._self_closing(match):
                return []
            result_list: list[Any] = []
            while True:
                nxt = self._peek()
                if nxt is None:
                    raise PlistError("Unterminated <array>")
                if nxt.group(1) == "/" and nxt.group(2).lower() == "array":
                    self.index += 1
                    return result_list
                result_list.append(self.parse_value())
        if tag == "true":
            if not self._self_closing(match):
                self._consume_close("true")
            return True
        if tag == "false":
            if not self._self_closing(match):
                self._consume_close("false")
            return False
        if tag == "string":
            return self._scalar_text(match, tag)
        if tag == "key":
            return self._scalar_text(match, tag)
        if tag == "integer":
            text = self._scalar_text(match, tag).strip()
            try:
                return int(text, 0)
            except ValueError:
                return int(text)
        if tag == "real":
            return float(self._scalar_text(match, tag).strip())
        if tag == "data":
            text = "".join(self._scalar_text(match, tag).split())
            return base64.b64decode(text) if text else b""
        if tag == "date":
            text = self._scalar_text(match, tag).strip()
            try:
                return datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return text
        if tag == "plist":
            value = self.parse_value()
            self._consume_close("plist")
            return value
        raise PlistError(f"Unsupported plist tag <{tag}>")


def loads(data: str | bytes) -> Any:
    """Parse an XML or binary plist."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if raw.startswith(b"bplist00"):
        import plistlib  # lazy: only binary plists need plistlib/pyexpat

        return plistlib.loads(raw)
    text = raw.decode("utf-8-sig")
    parser = _Parser(text)
    match = parser._peek()
    if match is None:
        raise PlistError("Empty plist")
    if match.group(2).lower() == "plist":
        parser.index += 1
        if parser._self_closing(match):
            return None
        value = parser.parse_value()
        parser._consume_close("plist")
        return value
    return parser.parse_value()


def load_file(path) -> Any:
    with open(path, "rb") as handle:
        return loads(handle.read())
