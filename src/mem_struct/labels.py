"""Humanise C field names into display labels."""

import re
from typing import List

_SPLIT_RE = re.compile(r"[_\-\s]+")
_TOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
_HEX_SUFFIX_RE = re.compile(r"0[xX][0-9a-fA-F]+")


# ``p_``/``ptr_``/``pHistory`` pointer prefixes (Ghidra convention).
# A lookahead keeps the camelCase hump letter (``pHistory`` -> ``History``);
# a bare leading ``p``/``ptr`` (``pass``, ``pitch``) is not a prefix.
_POINTER_PREFIX_RE = re.compile(r"^(?:ptr|p)(?:_|-|(?=[A-Z]))")


def is_pointer_name(field_name: str) -> bool:
    """True if ``field_name`` follows the ``p_``/``ptr_`` convention."""
    return bool(_POINTER_PREFIX_RE.match(field_name or ""))


def humanize_label(name: str) -> str:
    """Turn a C field name into a display label.

    Handles snake_case, camelCase, PascalCase, acronyms and digits::

        first_name             -> First name
        firstName / FirstName  -> First name
        weight_above_150_lbs   -> Weight above 150 lbs
        college                -> College
        p_history              -> History (``p_`` pointer prefix dropped)
        NFLTeam                -> NFL team
    """
    name = _POINTER_PREFIX_RE.sub("", name.strip(), count=1) or name
    tokens: List[str] = []
    for part in _SPLIT_RE.split(name.strip()):
        if not part:
            continue
        # ``0xNN`` suffixes (Ghidra auto-names) stay intact as one token.
        if _HEX_SUFFIX_RE.fullmatch(part):
            tokens.append(part.lower())
            continue
        tokens.extend(_TOKEN_RE.findall(part))
    if not tokens:
        return name
    words: List[str] = []
    for i, tok in enumerate(tokens):
        if tok.isupper() and len(tok) > 1 and tok.isalpha():
            words.append(tok)  # preserve acronyms (e.g. NFL)
        elif i == 0:
            words.append(tok[:1].upper() + tok[1:].lower())
        else:
            words.append(tok.lower())
    return " ".join(words)
