"""Parser for PostgreSQL slow-query logs (log_min_duration_statement).

Handles the default stderr format and any log_line_prefix, multi-line statements, and both
simple ("statement:") and extended-protocol ("execute <name>:") entries. Statements are
grouped by fingerprint (literals replaced with ?) and ranked by total time.
"""

import math
import re
from dataclasses import dataclass, field

from app.services.sql_guard import fingerprint, normalize

_DURATION = re.compile(r"duration:\s*(?P<ms>\d+(?:\.\d+)?)\s*ms\s+(?:statement|execute\s+[^:]*):\s?(?P<sql>.*)$")
# A line that starts a new log record: a timestamp, or "LOG:/ERROR:/..." with any prefix.
_RECORD_START = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}|\S.*?\b(?:LOG|ERROR|WARNING|FATAL|PANIC|DETAIL|HINT|CONTEXT|STATEMENT|NOTICE):\s)"
)
# Prepare/bind steps of the extended protocol report time too, but they are not the query run.
_SKIP = re.compile(r"duration:\s*[\d.]+\s*ms\s+(?:parse|bind)\s", re.IGNORECASE)


@dataclass
class Entry:
    ms: float
    sql: str


@dataclass
class Group:
    fingerprint: str
    normalized: str
    example: str
    durations: list[float] = field(default_factory=list)

    @property
    def calls(self) -> int:
        return len(self.durations)

    @property
    def total_ms(self) -> float:
        return sum(self.durations)

    @property
    def mean_ms(self) -> float:
        return self.total_ms / self.calls

    @property
    def max_ms(self) -> float:
        return max(self.durations)

    @property
    def p95_ms(self) -> float:
        ordered = sorted(self.durations)
        rank = max(0, math.ceil(0.95 * len(ordered)) - 1)
        return ordered[rank]


def parse_entries(text: str) -> list[Entry]:
    entries: list[Entry] = []
    current: Entry | None = None
    for line in text.splitlines():
        match = _DURATION.search(line)
        if match and not _SKIP.search(line):
            if current:
                entries.append(current)
            current = Entry(ms=float(match["ms"]), sql=match["sql"])
            continue
        if current is None:
            continue
        if _RECORD_START.match(line):
            entries.append(current)
            current = None
        elif line.strip():
            current.sql += "\n" + line.strip()
    if current:
        entries.append(current)
    return [e for e in entries if e.sql.strip()]


def aggregate(entries: list[Entry]) -> list[Group]:
    groups: dict[str, Group] = {}
    for e in entries:
        fp = fingerprint(e.sql)
        g = groups.get(fp)
        if g is None:
            g = groups[fp] = Group(fingerprint=fp, normalized=normalize(e.sql), example=e.sql.strip().rstrip(";"))
        g.durations.append(e.ms)
        # Keep the slowest concrete example: it is the most useful one to profile.
        if e.ms >= g.max_ms:
            g.example = e.sql.strip().rstrip(";")
    return sorted(groups.values(), key=lambda g: g.total_ms, reverse=True)
