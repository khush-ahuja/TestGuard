"""TestGuard: fail CI when a change quietly weakens the test suite."""

from .core import Finding, Report, analyze_diff, parse_diff

__all__ = ["Finding", "Report", "analyze_diff", "parse_diff"]
__version__ = "0.1.0"
