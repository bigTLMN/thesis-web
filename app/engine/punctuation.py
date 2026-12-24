from __future__ import annotations

import re

CJK_RE = re.compile(r"[\u3400-\u9fff\uF900-\uFAFF]")
CODE_HINT_RE = re.compile(r"[{}\[\]<>;=]|::|->|/\*|//")

HALF_TO_FULL = {
    ",": "，",
    ".": "。",
    ";": "；",
    ":": "：",
    "?": "？",
    "!": "！",
    "(": "（",
    ")": "）",
}

_NAME_CHARS = r"A-Za-z0-9_\-\u3400-\u9fff"
_EXT = r"[A-Za-z][A-Za-z0-9]{0,8}"
_PROTECTED_RE = re.compile(
    rf"""
    (?:https?://[^\s]+)
    |(?:file://[^\s]+)
    |(?:www\.[^\s]+)
    |(?:[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{{2,}})
    |(?:`[^`]+`)
    |(?:\\\\[^\s]+)
    |(?:(?<![A-Za-z0-9])[A-Za-z]:(?:[\\/][^\s]*|[^\s\\/:,，。.;；?!？！]*))
    |(?:(?<![A-Za-z0-9.])/[^\s,，。;；]+(?:/[^\s,，。;；]+)*)
    |(?:[{_NAME_CHARS}]+\([^)\s]{{1,40}}\)\.{_EXT})
    |(?:[{_NAME_CHARS}]+\.{_EXT})
    """,
    re.VERBOSE,
)


def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


def should_skip_text(text: str) -> bool:
    if not text or not has_cjk(text):
        return True
    if CODE_HINT_RE.search(text) and not has_cjk(text[:20]):
        return True
    return False


def _protected_mask(text: str) -> list[bool]:
    mask = [False] * len(text)
    for match in _PROTECTED_RE.finditer(text):
        for i in range(match.start(), match.end()):
            mask[i] = True
    return mask


def _ascii_alnum(ch: str) -> bool:
    return bool(ch) and ch.isascii() and ch.isalnum()


def _ascii_letter(ch: str) -> bool:
    return bool(ch) and ch.isascii() and ch.isalpha()


def _is_cjk_char(ch: str) -> bool:
    return bool(ch) and bool(CJK_RE.match(ch))


def _is_fullwidth_punct(ch: str) -> bool:
    return ch in {
        "，",
        "。",
        "；",
        "：",
        "？",
        "！",
        "（",
        "）",
        "、",
        "「",
        "」",
        "『",
        "』",
    }


def _period_keeps_identifier(prev: str, nxt: str) -> bool:
    if not _ascii_letter(nxt):
        return False
    return _is_cjk_char(prev) or _ascii_alnum(prev)


def _period_in_chinese_context(nxt: str) -> bool:
    if not nxt:
        return True
    if nxt.isspace():
        return True
    if _is_cjk_char(nxt) or _is_fullwidth_punct(nxt):
        return True
    return False


def convert_chinese_punctuation(text: str) -> str:
    if should_skip_text(text):
        return text
    chars = list(text)
    n = len(chars)
    protected = _protected_mask(text)
    for i, ch in enumerate(chars):
        if protected[i] or ch not in HALF_TO_FULL:
            continue
        prev = chars[i - 1] if i else ""
        nxt = chars[i + 1] if i + 1 < n else ""
        if _ascii_alnum(prev) and _ascii_alnum(nxt):
            continue
        if ch == ".":
            if _period_keeps_identifier(prev, nxt):
                continue
            if not _period_in_chinese_context(nxt):
                continue
            if not (_is_cjk_char(prev) or _is_cjk_char(nxt)):
                continue
        if ch in ",;:":
            if prev.isdigit() and nxt.isdigit():
                continue
            window = "".join(chars[max(0, i - 6) : min(n, i + 7)])
            if not has_cjk(window) and (prev.isascii() or nxt.isascii()):
                continue
        if ch in "()":
            window = "".join(chars[max(0, i - 4) : min(n, i + 5)])
            if not has_cjk(window):
                continue
        if ch in "?!":
            window = "".join(chars[max(0, i - 6) : min(n, i + 3)])
            if not has_cjk(window):
                continue
        chars[i] = HALF_TO_FULL[ch]
    return "".join(chars)
