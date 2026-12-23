"""Safety guards for file paths, SQL queries, and outbound URL fetches."""

from __future__ import annotations

import ipaddress
import re
import socket
from pathlib import Path
from urllib.parse import urlparse

_READ_ONLY_SQL_START = re.compile(
    r"^\s*(SELECT|WITH|PRAGMA|EXPLAIN|SHOW|DESCRIBE|DESC)\b", re.IGNORECASE
)
_SQL_MUTATION_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|GRANT|REVOKE|ATTACH|DETACH)\b",
    re.IGNORECASE,
)


def resolve_safe_path(user_path: str | Path, allowed_root: Path) -> Path:
    """Resolve a path and ensure it stays within allowed_root (prevents path traversal)."""
    root = allowed_root.resolve()
    candidate = Path(user_path)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    if resolved == root or root in resolved.parents:
        return resolved
    raise ValueError(f"Access denied: path '{user_path}' is outside allowed directory '{root}'.")


def validate_read_only_sql(query: str) -> str:
    """Allow only single read-only SQL queries."""
    cleaned = query.strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("SQL query cannot be empty.")
    if ";" in cleaned:
        raise ValueError("Multiple SQL statements are not allowed.")
    if not _READ_ONLY_SQL_START.match(cleaned):
        raise ValueError("Only read-only queries (SELECT, WITH, PRAGMA, EXPLAIN, SHOW, DESCRIBE) are allowed.")
    if _SQL_MUTATION_KEYWORDS.search(cleaned):
        raise ValueError("Mutating SQL keywords are blocked in autonomous read-only mode.")
    return cleaned


def validate_outbound_url(url: str, allow_private: bool = False) -> str:
    """Validate URL scheme and block private/loopback/link-local targets unless allowed."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http:// and https:// URLs are allowed.")
    hostname = parsed.hostname
    if not hostname:
        raise ValueError("URL must include a valid hostname.")

    if not allow_private:
        try:
            infos = socket.getaddrinfo(hostname, None)
        except socket.gaierror as exc:
            raise ValueError(f"Could not resolve hostname '{hostname}': {exc}") from exc
        for info in infos:
            ip_str = info[4][0]
            ip = ipaddress.ip_address(ip_str)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_multicast
            ):
                raise ValueError(
                    f"Blocked request to non-public address ({ip_str}) for host '{hostname}'."
                )
    return url.strip()


def sanitize_filename(name: str, fallback: str = "report") -> str:
    """Sanitize a filename stem to alphanumeric, dash, and underscore."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_")
    return cleaned[:80] or fallback
