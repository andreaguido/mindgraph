"""Taxonomy files: one `#ID Name` line per factor, followed by its definition and examples."""

import re
from pathlib import Path
from typing import Dict, Set

OUTCOME_ID = "999"


def taxonomy_ids(taxonomy_path: Path) -> Set[str]:
    """Factor IDs of a taxonomy file: every line that starts with #N."""
    text = Path(taxonomy_path).read_text(encoding="utf-8")
    return set(re.findall(r"^#(\d+)\b", text, flags=re.M))


def taxonomy_labels(taxonomy_path: Path) -> Dict[str, str]:
    """{factor ID: name} from the `#N Name` lines of a taxonomy file."""
    text = Path(taxonomy_path).read_text(encoding="utf-8")
    return {i: name.strip() for i, name in re.findall(r"^#(\d+)[ \t]+(.*)$", text, flags=re.M)}
