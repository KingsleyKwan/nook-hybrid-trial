#!/usr/bin/env python3
"""Original typography markup for hybrid-trial character turns.

A turn may mix scene narration, inner thought, action, and spoken
dialogue. Tags are invented for this trial and are not copied from
another app. If a turn has no markup, callers should display the
plain text unchanged (aside from ordinary HTML escaping).

Tags:
  {nar}場景／感官{/nar}
  {thought}內心{/thought}
  {act}動作{/act}
Spoken lines stay in 「…」 and are styled only when other markup is present.

Raw tags must never remain visible in the rendered HTML.
"""
from __future__ import annotations

import html
import re

TAG_NAMES = ("nar", "thought", "act")
CLASS_FOR = {
    "nar": "prose-nar",
    "thought": "prose-thought",
    "act": "prose-act",
    "say": "prose-say",
}

MARKUP_OPEN_RE = re.compile(r"\{(nar|thought|act)\}", re.I)
PAIR_OR_SPEECH_RE = re.compile(
    r"\{(nar|thought|act)\}(.*?)\{/\1\}|「([^」]*)」",
    re.S | re.I,
)
DANGLING_TAG_RE = re.compile(r"\{/?(nar|thought|act)\}", re.I)
SIDECAR_VISIBLE_RE = re.compile(
    r"</?(?:nook_state|nook_memory)\b[^>]*>",
    re.I,
)


def has_markup(text: str | None) -> bool:
    return bool(MARKUP_OPEN_RE.search(text or ""))


def strip_prose_markup(text: str | None) -> str:
    """Keep inner wording, drop the tag wrappers (for regex / fixtures)."""
    if not text:
        return ""
    source = str(text)

    def _inner(match: re.Match[str]) -> str:
        return match.group(2) or ""

    visible = re.sub(
        r"\{(nar|thought|act)\}(.*?)\{/\1\}",
        _inner,
        source,
        flags=re.S | re.I,
    )
    return DANGLING_TAG_RE.sub("", visible)


def _escape(text: str) -> str:
    return html.escape(text, quote=True)


def render_prose_html(text: str | None) -> str:
    """Return HTML for a bubble body. Raw tags are never shown.

    No-markup turns are escaped text only, matching today's plain display.
    """
    source = str(text or "")
    if not has_markup(source):
        return _escape(source)
    parts: list[str] = []
    last = 0
    for match in PAIR_OR_SPEECH_RE.finditer(source):
        parts.append(_escape(DANGLING_TAG_RE.sub("", source[last : match.start()])))
        if match.group(1):
            kind = match.group(1).lower()
            cls = CLASS_FOR.get(kind, "prose-nar")
            inner = match.group(2) or ""
            parts.append(f'<span class="{cls}">{_escape(inner)}</span>')
        else:
            spoken = match.group(3) or ""
            parts.append(f'<span class="prose-say">「{_escape(spoken)}」</span>')
        last = match.end()
    parts.append(_escape(DANGLING_TAG_RE.sub("", source[last:])))
    html_out = "".join(parts)
    # Belt-and-braces: no raw tag leftovers, no sidecar names.
    html_out = DANGLING_TAG_RE.sub("", html_out)
    html_out = SIDECAR_VISIBLE_RE.sub("", html_out)
    return html_out


def markup_instruction() -> str:
    """Compact reminder for writer / proofread prompts."""
    return (
        "可見回覆可用以下原創標記分開層次，只影響排版："
        "{nar}場景／感官{/nar}、{thought}內心{/thought}、{act}動作{/act}；"
        "對白用「」。唔使每句都包；短回覆可以只有對白或一段動作。"
        "無標記嘅正文仍然可以，會按普通正文顯示。"
        "對白用自然香港廣東話；旁白、動作同心理用香港繁體。"
        "唔好發明其他標籤，亦唔好把標記本身讀出嚟。"
    )
