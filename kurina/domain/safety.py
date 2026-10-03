from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterable, Optional


class MutationKind(str, Enum):
    CREATE_OUTPUT = "create_output"
    REPLACE_MANAGED_OUTPUT = "replace_managed_output"
    RENAME_MANAGED_OUTPUT = "rename_managed_output"
    COPY_TO_MANAGED_OUTPUT = "copy_to_managed_output"


@dataclass(frozen=True)
class MutationRequest:
    kind: MutationKind
    source: Optional[Path]
    destination: Path
    managed_root: Path
    network_destination: bool = False


class SafetyViolation(RuntimeError):
    pass


def _within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def assert_managed_mutation(request: MutationRequest) -> None:
    """Fail closed unless a media mutation is confined to Kurina-managed output.

    This is intentionally small and deterministic.  It is a second line of
    defence beneath workflow logic: source/library media must never become a
    mutation destination merely because a caller passed the wrong path.
    """
    if request.network_destination:
        raise SafetyViolation("Kurina-managed automatic mutations are disabled on network destinations")
    if not _within(request.destination, request.managed_root):
        raise SafetyViolation(
            f"Mutation destination escapes Kurina-managed output: {request.destination}"
        )
    if request.source is not None:
        try:
            if request.source.resolve() == request.destination.resolve():
                raise SafetyViolation("Source and destination resolve to the same media path")
        except OSError:
            pass


def assert_no_unexpected_loss(before: Iterable[str], after_root: Path, explicit_targets: Iterable[Path]) -> None:
    targets = set()
    for path in explicit_targets:
        try:
            targets.add(str(path.resolve()))
        except OSError:
            targets.add(str(path))
    missing = [raw for raw in before if raw not in targets and not Path(raw).exists()]
    if missing:
        preview = ", ".join(Path(x).name for x in missing[:5])
        raise SafetyViolation(f"Pre-existing managed output disappeared unexpectedly: {preview}")
