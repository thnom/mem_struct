"""In-memory dump image: string reads, pointer chasing, record access."""

import struct
from typing import Any, Dict, List, Optional, Sequence, Tuple

from mem_struct.formatting import (
    DEREF_FORMATS,
    REF_FORMATS,
    default_fmt_for_type,
    derived_value,
    field_label,
    field_rule,
    format_value,
)
from mem_struct.types import BE_TYPES, parse_int

Entry = Tuple[str, Any]  # ("raw", (start, end, label)) | ("field", field_dict)


class MemoryImage:
    """A raw dump plus its base address; knows how to read strings."""

    def __init__(self, data: bytes, mem_base: int) -> None:
        self.data = data
        self.mem_base = mem_base

    def __len__(self) -> int:
        return len(self.data)

    def read_cstring(self, addr: int, fmt: str, max_len: int = 64) -> Optional[str]:
        """Read a NUL-terminated string at virtual ``addr``.

        fmt: "str"/"ascii", "str16be"/"utf16be", "str16le"/"utf16le",
        or bare "str16" (big-endian). None if outside the dump.
        """
        offset = addr - self.mem_base
        if offset < 0 or offset >= len(self.data):
            return None
        raw = bytes(self.data[offset : offset + max_len * 2])
        if fmt in ("str16", "str16be", "utf16be"):
            return _decode_utf16(raw, ">")
        if fmt in ("str16le", "utf16le"):
            return _decode_utf16(raw, "<")
        return raw.split(b"\x00", 1)[0].decode("latin-1")

    def deref_chain(self, ptr: int, offsets: Sequence[Any]) -> Optional[int]:
        """Follow pointer hops: u32 at (current + offset) for each offset."""
        cur = ptr
        for off in offsets or []:
            pos = cur - self.mem_base + parse_int(off)
            if pos < 0 or pos + 4 > len(self.data):
                return None
            cur = struct.unpack_from(">I", self.data, pos)[0]
        return cur

    def get_record_bytes(
        self, group: Dict[str, Any], rec_idx: int
    ) -> Tuple[int, Optional[bytes]]:
        """Return (virtual address, record bytes or None if out of bounds)."""
        base_addr = parse_int(group["base_addr"])
        stride = parse_int(group["stride"])
        elem_addr = base_addr + rec_idx * stride
        offset = elem_addr - self.mem_base
        if offset < 0 or offset + stride > len(self.data):
            return elem_addr, None
        return elem_addr, self.data[offset : offset + stride]

    def target_bytes(self, addr: int, size: int) -> Optional[bytes]:
        """``size`` bytes at virtual ``addr``, or None if outside the dump.
        Used to open a pointer target in the inspector pane."""
        offset = addr - self.mem_base
        if offset < 0 or offset + size > len(self.data):
            return None
        return bytes(self.data[offset : offset + size])

    def preview_target(self, ptr: int, preview_bytes: int = 16) -> Optional[str]:
        """One-line preview of an untyped pointer target, for ``ref`` fields.

        Looks like ``0x8099546c -> 00 80 00 0a 00 91 00 27 …`` -- the target's
        first bytes as hex, or its readable str16/ascii text when the
        target plainly is a string. Returns None (caller shows the bare
        address) when the pointer is NULL/missing/out of bounds or the
        target is all zero bytes (no information beyond "empty").
        """
        if ptr == 0:
            return None
        raw = self.target_bytes(ptr, preview_bytes)
        if raw is None or not any(raw):
            return None
        for fmt in ("str16be", "str"):
            try:
                text = self.read_cstring(ptr, fmt, max(1, preview_bytes // 2))
            except Exception:
                text = None
            if text and all(32 <= ord(c) < 127 for c in text):
                return text
        return " ".join(f"{b:02x}" for b in raw)

    def format_field_value(
        self,
        raw_val: Any,
        f_type: str,
        rule: Dict[str, Any],
        field_name: str = "",
    ) -> str:
        """Format one unpacked value, honouring deref/base_value/also.

        ``field_name`` enables the name-sensitive default: a pointer
        field named ``p_*`` defaults to the ``ref`` preview (see
        :func:`default_fmt_for_type`) rather than a bare address.
        """
        fmt = rule.get("fmt") or default_fmt_for_type(f_type, field_name)
        deref = rule.get("deref") or []
        if f_type in ("ptr", "ptr64") and (
            fmt in DEREF_FORMATS or fmt == "ptr" or fmt in REF_FORMATS or deref
        ):
            return self._format_pointer(int(raw_val), f_type, fmt, deref, rule)
        value = _apply_base(raw_val, f_type, fmt, rule)
        primary = format_value(value, f_type, fmt)
        extras = _derived_extras(value, rule.get("also"))
        return f"{primary} ({', '.join(extras)})" if extras else primary

    def sort_key_value(
        self,
        raw_val: Any,
        f_type: str,
        rule: Dict[str, Any],
        field_name: str = "",
        display_text: str = "",
    ) -> Any:
        """Sortable value for a field: what the user sees, not raw bits.

        Pointer fields whose display dereferences to a string (e.g.
            ``first_name`` ptr -> str16be) sort by that string, returned
            here as a str. Deref-format pointers with a NULL/OOB/empty
            target return ``"<oob>"`` so they always sort last, matching
            the missing-value rank in datasheet_sort. Plain address/ref
            pointers keep sorting by address -- but a ``ref`` field whose
            target previews as text sorts by the preview's text part.
            Non-pointers return the raw numeric value (ints/bytes/floats
            downstream turn into numeric/byte keys as before).
        """
        if f_type not in ("ptr", "ptr64"):
            return raw_val
        fmt = rule.get("fmt") or default_fmt_for_type(f_type, field_name)
        deref = rule.get("deref") or []
        ptr = int(raw_val)
        if ptr == 0:
            return "NULL" if fmt in DEREF_FORMATS or deref else ptr
        target = self.deref_chain(ptr, deref) if deref else ptr
        if target is None:
            return "<oob>" if fmt in DEREF_FORMATS or deref else ptr
        if fmt in DEREF_FORMATS:
            text = self.read_cstring(target, fmt, int(rule.get("max_len", 64)))
            if text is None:
                return "<oob>"
            # Empty string target: display is "0x… <empty>"; keep it
            # last-ish by returning the marker the display carries.
            return text if text else "<oob>"
        if fmt in REF_FORMATS:
            # Display is "0xADDR -> preview". Sort by the preview when
            # present (usually a hex blob or a string), else address.
            if " -> " in display_text:
                preview = display_text.split(" -> ", 1)[1]
                if preview and preview != "<oob>":
                    return preview
            if display_text.endswith("<oob>"):
                return "<oob>"
            return ptr
        return target

    def _format_pointer(
        self,
        ptr: int,
        f_type: str,
        fmt: Optional[str],
        deref: Sequence[Any],
        rule: Dict[str, Any],
    ) -> str:
        width = BE_TYPES[f_type][0] * 2
        if ptr == 0:
            return "NULL"
        target = self.deref_chain(ptr, deref) if deref else ptr
        if target is None:
            return f"0x{ptr:0{width}x} <oob>"
        if fmt in DEREF_FORMATS:
            text = self.read_cstring(target, fmt, int(rule.get("max_len", 64)))
            if text is None:
                return f"0x{target:0{width}x} <oob>"
            return text if text else f"0x{target:0{width}x} <empty>"
        if fmt in REF_FORMATS:
            max_len = int(rule.get("max_len", 16))
            preview = self.preview_target(target, max_len)
            addr = f"0x{target:0{width}x}"
            return f"{addr} -> {preview}" if preview else addr
        return "NULL" if target == 0 else f"0x{target:0{width}x}"


def _decode_utf16(raw: bytes, endian: str) -> str:
    count = len(raw) // 2
    units = struct.unpack(f"{endian}{count}H", raw[: count * 2])
    chars: List[str] = []
    for unit in units:
        if unit == 0:
            break
        chars.append(chr(unit) if 32 <= unit < 127 else "\ufffd")
    return "".join(chars)


def _apply_base(
    raw_val: Any, f_type: str, fmt: Optional[str], rule: Dict[str, Any]
) -> Any:
    base = rule.get("base_value")
    if base is None or f_type in ("ptr", "ptr64") or fmt in DEREF_FORMATS:
        return raw_val
    try:
        return raw_val + parse_int(base)
    except (TypeError, ValueError):
        return raw_val


def _derived_extras(value: Any, also: Any) -> List[str]:
    kinds = [also] if isinstance(also, str) else list(also or [])
    return [d for d in (derived_value(value, k) for k in kinds) if d]


def build_entries(st_def: Dict[str, Any], stride: int, show_raw: bool) -> List[Entry]:
    """Ordered entries: raw gaps interleaved with fields (offset order)."""
    fields = sorted(st_def.get("fields", []), key=lambda f: int(f["offset"]))
    entries: List[Entry] = []
    cursor = 0
    for field in fields:
        f_off = int(field["offset"])
        if show_raw and f_off > cursor:
            entries.append(("raw", (cursor, f_off, _raw_label(cursor, f_off))))
        entries.append(("field", field))
        cursor = max(cursor, f_off + BE_TYPES[field["type"]][0])
    if show_raw and cursor < stride:
        entries.append(("raw", (cursor, stride, _raw_label(cursor, stride))))
    return entries


def _raw_label(start: int, end: int) -> str:
    return f"Unset +0x{start:02x}..0x{end:02x}"


def record_tsv_lines(
    image: MemoryImage,
    structs_map: Dict[str, Any],
    project_cfg: Dict[str, Any],
    group: Dict[str, Any],
    rec_idx: int,
    show_raw: bool = True,
) -> List[str]:
    """Return [header, row] TSV lines for one record."""
    st_name = group["struct"]
    stride = parse_int(group["stride"])
    st_def = structs_map.get(st_name, {"name": st_name, "size": stride, "fields": []})
    fmt_map = (project_cfg.get("formats") or {}).get(st_name, {})
    entries = build_entries(st_def, stride, show_raw)
    header = "Address\t" + "\t".join(
        payload[2] if kind == "raw" else field_label(fmt_map, payload["name"])
        for kind, payload in entries
    )
    elem_addr, chunk = image.get_record_bytes(group, rec_idx)
    values = [f"0x{elem_addr:08x}"]
    for kind, payload in entries:
        values.append(_entry_value(image, chunk, kind, payload, fmt_map))
    return [header, "\t".join(values)]


def _entry_value(
    image: MemoryImage,
    chunk: Optional[bytes],
    kind: str,
    payload: Any,
    fmt_map: Dict[str, Any],
) -> str:
    if chunk is None:
        return "<oob>"
    if kind == "raw":
        return chunk[payload[0] : payload[1]].hex(" ")
    f_off = int(payload["offset"])
    size, code = BE_TYPES[payload["type"]]
    if f_off + size > len(chunk):
        return "<oob>"
    raw_val = struct.unpack_from(f">{code}", chunk, f_off)[0]
    return image.format_field_value(
        raw_val,
        payload["type"],
        field_rule(fmt_map, payload["name"]),
        payload["name"],
    )
