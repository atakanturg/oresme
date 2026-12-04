from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from oresme.providers.base import Message, Provider
from oresme.tools.cad import CadError, run_cad_script

from .history import ProjectHistory
from .requirements import Requirement
from .validation import Measurement

SYSTEM = """You write build123d (Python) scripts that model ONE physical part.
Rules: `from build123d import *`; units are millimetres; assign the final Shape to a variable named `result`;
no file I/O, no prints, no network. Reply with a single ```python code block and nothing else.
Do not claim the part meets requirements; it will be measured by a CAD kernel and you will be told the results."""


@dataclass
class CadDesign:
    script: str
    error: str | None = None


class CadBackend:
    def __init__(self, provider: Provider, objective: str, project: Path, density_g_cm3: float = 1.24):
        self.provider, self.objective, self.project = provider, objective, Path(project)
        self.density = density_g_cm3
        self.history = ProjectHistory(self.project)
        self._last: CadDesign | None = None
        self._n = 0
        self.history.record("assumption", text=f"material density {density_g_cm3} g/cm3")

    def design(self, requirements: list[Requirement], feedback: str | None) -> CadDesign:
        reqs = "\n".join(f"- {r.id}: {r.text} ({r.metric} {r.comparator} {r.target}{r.unit} ±{r.tolerance})"
                         for r in requirements)
        msgs = [Message("system", SYSTEM), Message("user", f"Objective: {self.objective}\nRequirements:\n{reqs}")]
        if self._last:
            msgs.append(Message("assistant", f"```python\n{self._last.script}\n```"))
            problem = f"The script failed to run:\n{self._last.error}" if self._last.error else f"Validation results:\n{feedback}"
            msgs.append(Message("user", f"{problem}\nFix the script."))
        text = self.provider.complete(msgs).text
        m = re.search(r"```(?:python)?\n(.*?)```", text, re.S)
        self._last = CadDesign((m.group(1) if m else text).strip())
        return self._last

    def measure(self, design: CadDesign) -> list[Measurement]:
        self._n += 1
        try:
            res = run_cad_script(design.script, self.project / f"iter{self._n}", self.density)
        except CadError as e:
            design.error = str(e)
            self.history.record("execution_error", iteration=self._n, error=design.error)
            return []
        self.history.record("measurements", iteration=self._n,
                            values={m.metric: m.value for m in res.measurements}, step=str(res.step_path))
        return res.measurements
