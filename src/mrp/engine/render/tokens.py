"""Shared tokenizer for unbreakable identifiers, dates and signed numbers.

The DOCX layout normaliser and the PDF acceptance check must agree on what a
numeric token is. In particular an explicit plus or a minus belongs to the
number (``+4.1840``, ``-0.0031``), while hyphens inside ISO dates stay part of
the identifier. Unicode minus U+2212 is normalised to ASCII minus because PDF
font mappings may emit either form.
"""

from __future__ import annotations

import re

_MIN_CORE_LENGTH = 6
_TOKEN_RE = re.compile(r"[+\-\u2212]?[A-Za-z0-9][A-Za-z0-9_.%:/+\-\u2212]*")


def normalize_token_text(text: str) -> str:
    return text.replace("\u2212", "-")


def unbreakable_tokens(text: str) -> list[str]:
    """Return normalized tokens with a signed/unsigned core of at least 6 chars."""

    tokens: list[str] = []
    for match in _TOKEN_RE.finditer(normalize_token_text(str(text))):
        token = match.group(0).rstrip(".:/+-")
        if not token:
            continue
        core = token.lstrip("+-")
        if len(core) >= _MIN_CORE_LENGTH:
            tokens.append(token)
    return tokens
