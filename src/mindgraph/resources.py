"""Prompts and taxonomies shipped with the package."""

from importlib.resources import files
from pathlib import Path

_KINDS = {"prompts": ".md", "taxonomies": ".txt"}


def list_builtin(kind: str) -> list:
    """Names of the built-in prompts or taxonomies (kind = "prompts" or "taxonomies")."""
    ext = _KINDS[kind]
    return sorted(p.name[: -len(ext)] for p in files("mindgraph").joinpath(kind).iterdir() if p.name.endswith(ext))


def builtin_path(kind: str, name: str) -> Path:
    """Path of a built-in prompt or taxonomy, by name with or without extension."""
    ext = _KINDS[kind]
    fname = name if name.endswith(ext) else name + ext
    path = Path(str(files("mindgraph").joinpath(kind, fname)))
    if not path.is_file():
        raise FileNotFoundError(f"No built-in {kind[:-1] if kind == 'prompts' else 'taxonomy'} '{name}'. "
                                f"Available: {', '.join(list_builtin(kind))}")
    return path


def resolve(kind: str, value: str) -> Path:
    """A file path if it exists, otherwise the built-in file of that name."""
    p = Path(value)
    if p.is_file():
        return p
    try:
        return builtin_path(kind, value)
    except FileNotFoundError as e:
        raise FileNotFoundError(f"'{value}' is neither a file nor a built-in name. {e}") from None
