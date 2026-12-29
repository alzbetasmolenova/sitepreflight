"""Data types shared by the crawler, the rules and the reporters."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import IntEnum


class Severity(IntEnum):
    NOTICE = 1
    WARNING = 2
    ERROR = 3

    def __str__(self) -> str:
        return self.name.lower()

    @classmethod
    def parse(cls, value: str) -> Severity:
        try:
            return cls[value.strip().upper()]
        except KeyError:
            choices = ", ".join(str(s) for s in cls)
            raise ValueError(f"unknown severity {value!r} (choose from {choices})") from None


@dataclass(frozen=True)
class Issue:
    rule: str
    severity: Severity
    url: str
    message: str
    line: int | None = None
    context: str | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["severity"] = str(self.severity)
        return d


@dataclass
class Response:
    url: str  # requested URL
    final_url: str  # after redirects
    status: int  # 0 when the request failed
    content_type: str = ""
    body: bytes = b""
    redirects: list[str] = field(default_factory=list)
    error: str | None = None
    elapsed: float = 0.0

    @property
    def ok(self) -> bool:
        return self.error is None and 200 <= self.status < 400

    @property
    def is_html(self) -> bool:
        return self.content_type.split(";")[0].strip().lower() in (
            "text/html",
            "application/xhtml+xml",
        )

    def text(self) -> str:
        charset = "utf-8"
        for part in self.content_type.split(";")[1:]:
            key, _, value = part.strip().partition("=")
            if key.lower() == "charset" and value:
                charset = value.strip("\"'")
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")

    def describe_failure(self) -> str:
        return self.error if self.error else f"HTTP {self.status}"


@dataclass
class Report:
    start_url: str
    pages: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    checked_links: int = 0
    skipped: list[str] = field(default_factory=list)  # e.g. limited by max_pages
    duration: float = 0.0

    def count(self, severity: Severity) -> int:
        return sum(1 for i in self.issues if i.severity == severity)

    def worst(self) -> Severity | None:
        return max((i.severity for i in self.issues), default=None)
