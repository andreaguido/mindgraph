"""Append-only JSONL cache of coded answers.

A record is reused only if the instrument (coding_version), the participant and the exact
text all match, so a changed prompt, model, setting or answer is always recoded. Failed
codings are never cached: re-running the same command codes only what is missing.
"""

import hashlib
import json
from pathlib import Path
from typing import Dict, Iterable, Tuple

Key = Tuple[str, str, str]


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def key(coding_version: str, participant_code: str, text: str) -> Key:
    return (coding_version, participant_code, text_hash(text))


def load(path) -> Dict[Key, dict]:
    path = Path(path)
    out: Dict[Key, dict] = {}
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            out[(r["coding_version"], r["participant_code"], r["text_sha256"])] = r
    return out


def append(path, records: Iterable[dict]) -> int:
    """Append successful records (analysis is not None); returns how many were written."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("a", encoding="utf-8") as f:
        for r in records:
            if r.get("analysis") is None:
                continue
            row = {k: v for k, v in r.items() if k != "narrative"}
            row["text_sha256"] = text_hash(r["narrative"])
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    return n
