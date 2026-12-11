"""Core type tables and integer parsing helpers (no Qt dependency)."""

from typing import Any, Dict, Tuple

# App type -> (size in bytes, struct format code) for big-endian unpacking.
BE_TYPES: Dict[str, Tuple[int, str]] = {
    "u8": (1, "B"),
    "i8": (1, "b"),
    "u16": (2, "H"),
    "i16": (2, "h"),
    "u32": (4, "I"),
    "i32": (4, "i"),
    "u64": (8, "Q"),
    "i64": (8, "q"),
    "f32": (4, "f"),
    "f64": (8, "d"),
    "ptr": (4, "I"),
    "ptr64": (8, "Q"),
}

# Ghidra C type -> app type mapping.
GHIDRA_TYPE_MAP: Dict[str, str] = {
    # GameCube / 32-bit target: Ghidra `pointer` is 4 bytes. Verified
    # against the mem1 dump: 0x54 stride, first_name @0x10, surname @0x14.
    # (For a 64-bit target this would be "ptr64" / 0x58.)
    "pointer": "ptr",
    "byte": "u8",
    "ubyte": "u8",
    "char": "u8",
    "short": "i16",
    "ushort": "u16",
    "int": "i32",
    "uint": "u32",
    "long": "i64",
    "ulong": "u64",
    "float": "f32",
    "double": "f64",
    "undefined": "undefined",  # padding -- skipped during parse
}


def parse_hex_int(text: str) -> int:
    """Parse a hex string, with or without a ``0x`` prefix."""
    return int(text.strip().lower(), 16)


def parse_int(value: Any) -> int:
    """Parse an int from JSON-ish data.

    Accepts a number, a decimal string, or a ``0x...`` hex string.
    JSON numbers are decimal-only, so addresses in project.json are
    written as hex strings (``"0x80000000"``) for readability.
    """
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text.lower().startswith("0x"):
        return int(text, 16)
    return int(text, 10)
