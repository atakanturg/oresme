from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from oresme.calc.materials import Material
from oresme.harness.spec import ProjectSpec
from oresme.harness.validation import Measurement


@dataclass
class DesignState:
    """Mutable design under work. The ledger is written only by tools; each entry is stamped with the hash of
    the design that produced it, so measurements of an older design can never satisfy a requirement."""
    spec: ProjectSpec
    material: Material
    project: Path
    script: str = ""
    params: dict[str, float] = field(default_factory=dict)
    step: Path | None = None
    pcb: Path | None = None
    pcb_hash: str | None = None
    built_hash: str | None = None
    ledger: dict[str, tuple[Measurement, str]] = field(default_factory=dict)
    build_n: int = 0
    delivered: bool = False
    pcb_fixes: list = field(default_factory=list)
    mesh: object = None          # tessellated mesh of the current build (cache)
    print_details: dict | None = None   # print3d result for the current design (orientation, ranking)
    print_hash: str | None = None
    part_materials: dict = field(default_factory=dict)   # agent-chosen {label: material}, only where the spec's agent_chooses_material allows
    robot: dict = field(default_factory=dict)   # kinematic-chain description set by set_robot (agent-owned design; payloads/poses are spec-owned)
    concept: dict = field(default_factory=dict)      # playbook concept matrix (agent-authored, audited by harness/playbook.py)
    backers: list = field(default_factory=list)      # playbook first-principles hand calcs vs model metrics
    refine_log: list = field(default_factory=list)   # playbook weakest-link iterations
    frame: dict = field(default_factory=dict)   # structural-frame description set by set_frame (agent-owned geometry/profiles; supports/loads/limits are spec-owned)
    delivered_hash: str | None = None

    def design_hash(self) -> str:
        d = {"s": self.script, "p": self.params, "m": self.material.name}
        if self.robot:
            d["r"] = self.robot
        if self.frame:
            d["f"] = self.frame
        if self.part_materials or getattr(self.spec, "materials", None):
            d["pm"] = {**getattr(self.spec, "materials", {}), **self.part_materials}
        blob = json.dumps(d, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]

    def material_for(self, label: str) -> Material:
        """Material of a labelled solid: spec mapping (harness-owned) > agent choice (where allowed) > project default."""
        from oresme.calc.materials import get_material
        name = getattr(self.spec, "materials", {}).get(label) or self.part_materials.get(label)
        return get_material(name) if name else self.material

    def has_part_materials(self) -> bool:
        return bool(getattr(self.spec, "materials", None) or self.part_materials)

    def part_density(self) -> dict:
        """{label: g/cm3} overrides for the CAD worker's mass properties."""
        return {k: self.material_for(k).density_g_cm3 for k in {**getattr(self.spec, "materials", {}), **self.part_materials}}

    def part_color(self) -> dict:
        return {k: self.material_for(k).color for k in {**getattr(self.spec, "materials", {}), **self.part_materials}}

    def part_mats(self, parts) -> dict | None:
        """{label: Material} for every solid in `parts` (None when parts are unknown)."""
        return {p["label"]: self.material_for(p["label"]) for p in parts} if parts else None

    def materials_used(self) -> list[str]:
        names = {self.material.name} | {self.material_for(k).name for k in {**getattr(self.spec, "materials", {}), **self.part_materials}}
        return sorted(names)

    def record(self, m: Measurement, key: str | None = None) -> None:
        self.ledger[key or m.metric] = (m, self.design_hash())

    def current_measurements(self) -> list[Measurement]:
        h = self.design_hash()
        out = []
        for key, (m, mh) in self.ledger.items():
            if mh == h:
                out.append(Measurement(key, m.value, m.evidence, m.source))
        return out

    def stale_keys(self) -> list[str]:
        h = self.design_hash()
        return [k for k, (_, mh) in self.ledger.items() if mh != h]
