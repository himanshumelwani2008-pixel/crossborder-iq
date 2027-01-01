"""Payment reference normalisation.

Bank matching belongs to Backend C. Backend B no longer matches bank lines.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional


@lru_cache(maxsize=100_000)
def reference_key(text: Optional[str]) -> str:
    return "".join(c for c in (text or "").upper() if c.isalnum())
