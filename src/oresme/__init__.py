__version__ = "0.0.1"


def knowledge_dir():
    """knowledge/ markdown: shipped inside the wheel as oresme/knowledge, else the repo checkout's knowledge/."""
    from pathlib import Path
    here = Path(__file__).resolve().parent
    for c in (here / "knowledge", here.parents[1] / "knowledge"):
        if c.is_dir():
            return c
    return here / "knowledge"
