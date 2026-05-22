"""Application package initialization and compatibility shims."""

from __future__ import annotations

import warnings


warnings.filterwarnings(
	"ignore",
	message=r"Core Pydantic V1 functionality isn't compatible with Python 3\.14 or greater\.",
	category=UserWarning,
	module=r"langchain_core\._api\.deprecation",
)


def _ensure_langchain_compat() -> None:
	try:
		import langchain_core.exceptions as lc_exceptions
	except Exception:
		return

	if hasattr(lc_exceptions, "ContextOverflowError"):
		return

	class ContextOverflowError(Exception):
		"""Compatibility shim for langchain_openai expecting newer langchain_core."""

	lc_exceptions.ContextOverflowError = ContextOverflowError


_ensure_langchain_compat()
