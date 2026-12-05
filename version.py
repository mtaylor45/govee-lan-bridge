"""Govee LAN Bridge — release version.

Single source of truth for the version string. Surfaced in
``GET /api/status`` (``"version"`` key) and in the web UI footer.
Keep it semver-like ``X.Y.Z`` — see tests/test_version.py.
"""

VERSION = "1.1.2"
