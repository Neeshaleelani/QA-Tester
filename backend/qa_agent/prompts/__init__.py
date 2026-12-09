"""Versioned prompt files. One file per agent, e.g. ``planner.v1.md``.

Editing a prompt means adding ``planner.v2.md``, never changing v1, so a stored run
can always say exactly which prompt produced its results.
"""

from dataclasses import dataclass
from pathlib import Path

_DIR = Path(__file__).parent


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    text: str


def load_prompt(name: str, version: int = 1) -> Prompt:
    path = _DIR / f"{name}.v{version}.md"
    return Prompt(name=name, version=version, text=path.read_text(encoding="utf-8"))
