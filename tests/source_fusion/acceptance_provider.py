"""Private acceptance capabilities based on the active libass provider."""
from enum import Enum
import unittest


class Capability(Enum):
    RENDER_ONLY = "coretext"
    CONTROLLED_FONT_ISOLATION = "fontconfig"


def capability(provider):
    try:
        return Capability(provider.strip().lower())
    except ValueError as exc:
        raise AssertionError(f"Unknown libass provider: {provider!r}") from exc


def require_controlled(capabilities):
    if set(capabilities) == {Capability.RENDER_ONLY}:
        reason = "Controlled font isolation unavailable with CoreText provider"
        print("UNSUPPORTED", reason)
        raise unittest.SkipTest(reason)
    if set(capabilities) != {Capability.CONTROLLED_FONT_ISOLATION}:
        raise AssertionError("Missing or inconsistent renderer capabilities")
