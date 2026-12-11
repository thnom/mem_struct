"""Project configuration loading (project.json + dump + C header)."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from mem_struct.cheader import parse_c_header
from mem_struct.dump import MemoryImage
from mem_struct.types import parse_int

DEFAULT_MEM_BASE = 0x80000000


@dataclass
class Project:
    """Everything loaded from disk: config, structs, and the dump image."""

    cfg: Dict[str, Any] = field(default_factory=dict)
    mem_base: int = DEFAULT_MEM_BASE
    groups: List[Dict[str, Any]] = field(default_factory=list)
    structs_map: Dict[str, Any] = field(default_factory=dict)
    image: MemoryImage = field(
        default_factory=lambda: MemoryImage(b"", DEFAULT_MEM_BASE)
    )
    dump_path: Path = Path("")
    dump_source: str = ""

    @property
    def formats(self) -> Dict[str, Any]:
        return self.cfg.get("formats") or {}


def load_project(project_path: Path, header_path: Path, fallback_dump: Path) -> Project:
    """Load project.json, its dump, and C-header structs from disk.

    ``dump_path`` in project.json (absolute) wins over the fallback dump,
    so a large dump can stay outside this repo (dumps are gitignored;
    see data/project.example.json). Structs come from the C header
    (single source of truth).
    """
    cfg = _load_cfg(project_path)
    project = Project(cfg=cfg)
    project.mem_base = parse_int(cfg.get("mem_base", DEFAULT_MEM_BASE))
    project.groups = cfg.get("groups", [])
    _load_dump_into(project, cfg, fallback_dump)
    project.structs_map = _load_structs(header_path)
    return project


def _load_cfg(project_path: Path) -> Dict[str, Any]:
    if project_path.exists():
        return json.loads(project_path.read_text())
    return {"groups": [], "formats": {}, "mem_base": DEFAULT_MEM_BASE}


def _load_dump_into(project: Project, cfg: Dict[str, Any], fallback_dump: Path) -> None:
    raw = cfg.get("dump_path")
    dump_path = Path(raw).expanduser() if raw else fallback_dump
    project.dump_path = dump_path
    if dump_path.exists():
        data = dump_path.read_bytes()
        project.dump_source = str(dump_path)
    else:
        data = bytearray(0x1000)
        project.dump_source = f"(missing: {dump_path}; empty fallback)"
    project.image = MemoryImage(bytes(data), project.mem_base)


def _load_structs(header_path: Path) -> Dict[str, Any]:
    if not header_path.exists():
        return {}
    parsed = parse_c_header(header_path.read_text())
    return {item["name"]: item for item in parsed if "name" in item}
