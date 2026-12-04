"""Non-secret user preferences in ~/.config/oresme/config.toml. Credentials are never read or stored."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

DEFAULTS = {"provider": "", "model": "", "projects_dir": "~/Oresme", "editors": {"mechanical": "FreeCAD", "electronics": "KiCad"}}


def config_path() -> Path:
    base = os.environ.get("ORESME_CONFIG_DIR")
    return (Path(base) if base else Path.home() / ".config" / "oresme") / "config.toml"


def load() -> dict:
    cfg = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    p = config_path()
    if p.exists():
        try:
            data = tomllib.loads(p.read_text())
        except tomllib.TOMLDecodeError:
            return cfg
        for k in ("provider", "model", "projects_dir"):
            if isinstance(data.get(k), str):
                cfg[k] = data[k]
        if isinstance(data.get("editors"), dict):
            cfg["editors"].update({k: str(v) for k, v in data["editors"].items()})
    return cfg


def exists() -> bool:
    return bool(config_path().exists() and load()["provider"])


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def save(cfg: dict) -> Path:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"provider = {_q(cfg['provider'])}", f"model = {_q(cfg.get('model', ''))}",
             f"projects_dir = {_q(cfg['projects_dir'])}", "", "[editors]"]
    lines += [f"{k} = {_q(v)}" for k, v in cfg["editors"].items()]
    p.write_text("\n".join(lines) + "\n")
    return p


def projects_dir(cfg: dict | None = None) -> Path:
    return Path((cfg or load())["projects_dir"]).expanduser()
