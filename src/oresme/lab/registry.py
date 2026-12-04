"""Append-only, hash-chained run registry. Editing or deleting any past record breaks verification, so results
cannot be quietly improved after the fact."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import time
from pathlib import Path


def _h(obj: dict) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Registry:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def records(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]

    def append(self, kind: str, **data) -> dict:
        reserved = {"seq", "hash", "prev"} & data.keys()
        if reserved:
            raise ValueError(f"registry fields are reserved: {', '.join(sorted(reserved))}")
        # Lock the same file descriptor used to inspect and append. The lock is
        # advisory and process-wide, so every registry writer must use this API.
        with self.path.open("a+", encoding="utf-8") as f:
            _lock(f)
            try:
                f.seek(0)
                lines = f.read().splitlines()
                recs = []
                for line_no, line in enumerate(lines, 1):
                    if not line.strip():
                        continue
                    try:
                        recs.append(json.loads(line))
                    except json.JSONDecodeError as e:
                        raise ValueError(f"cannot append to malformed registry {self.path}: invalid JSON on line {line_no}; choose a fresh registry path") from e
                ok, message = self._verify_records(recs)
                if not ok:
                    raise ValueError(f"cannot append to invalid registry {self.path}: {message}; choose a fresh registry path")
                body = {"seq": len(recs), "t": time.time(), "kind": kind,
                        "prev": recs[-1]["hash"] if recs else "0" * 64, **data}
                rec = {**body, "hash": _h(body)}
                f.seek(0, os.SEEK_END)
                f.write(json.dumps(rec, sort_keys=True) + "\n")
                f.flush()
                os.fsync(f.fileno())
                return rec
            finally:
                _unlock(f)

    @staticmethod
    def _verify_records(records: list[dict]) -> tuple[bool, str]:
        prev = "0" * 64
        for i, r in enumerate(records):
            try:
                body = {k: v for k, v in r.items() if k != "hash"}
                valid = r["seq"] == i and r["prev"] == prev and _h(body) == r["hash"]
            except (KeyError, TypeError):
                valid = False
            if not valid:
                return False, f"chain broken at record {i}"
            prev = r["hash"]
        return True, "ok"

    def verify(self) -> tuple[bool, str]:
        try:
            return self._verify_records(self.records())
        except (json.JSONDecodeError, OSError) as e:
            return False, f"registry cannot be read: {e}"


def _lock(file) -> None:
    if platform.system() == "Windows":
        import msvcrt
        file.seek(0, os.SEEK_END)
        if file.tell() == 0:
            file.write(" ")
            file.flush()
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)
        file.seek(0, os.SEEK_END)
    else:
        import fcntl
        fcntl.flock(file.fileno(), fcntl.LOCK_EX)


def _unlock(file) -> None:
    if platform.system() == "Windows":
        import msvcrt
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(file.fileno(), fcntl.LOCK_UN)
