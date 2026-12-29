"""Configuration from ``sitepreflight.toml`` or ``[tool.sitepreflight]`` in pyproject.toml."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import Severity
from .rules import RULES

DEFAULT_FILES = ("sitepreflight.toml", ".sitepreflight.toml")


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    fail_on: Severity | None = Severity.ERROR  # None = never fail
    ignore: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    max_pages: int = 200
    external: bool = False
    respect_robots: bool = True
    timeout: float = 10.0
    workers: int = 8
    severity: dict[str, Severity] = field(default_factory=dict)  # per-rule overrides

    KEYS = (
        "fail_on",
        "ignore",
        "exclude",
        "max_pages",
        "external",
        "respect_robots",
        "timeout",
        "workers",
        "severity",
    )


def _check_rules(ids: list[str], where: str) -> None:
    unknown = [i for i in ids if i not in RULES]
    if unknown:
        raise ConfigError(f"{where}: unknown rule(s): {', '.join(unknown)}")


def check_patterns(patterns: list[str], where: str) -> None:
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f"{where}: invalid exclude pattern {pattern!r}: {exc}") from None


def from_mapping(data: dict[str, Any], source: str = "config") -> Config:
    cfg = Config()
    unknown = set(data) - set(Config.KEYS)
    if unknown:
        raise ConfigError(f"{source}: unknown key(s): {', '.join(sorted(unknown))}")

    def expect(key: str, kind: type | tuple[type, ...]) -> Any:
        value = data[key]
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            raise ConfigError(f"{source}: '{key}' has the wrong type")
        return value

    try:
        if "fail_on" in data:
            value = expect("fail_on", str)
            cfg.fail_on = None if value.strip().lower() == "never" else Severity.parse(value)
        if "ignore" in data:
            cfg.ignore = [str(x) for x in expect("ignore", list)]
            _check_rules(cfg.ignore, source)
        if "exclude" in data:
            cfg.exclude = [str(x) for x in expect("exclude", list)]
            check_patterns(cfg.exclude, source)
        if "max_pages" in data:
            cfg.max_pages = expect("max_pages", int)
        if "external" in data:
            cfg.external = expect("external", bool)
        if "respect_robots" in data:
            cfg.respect_robots = expect("respect_robots", bool)
        if "timeout" in data:
            cfg.timeout = float(expect("timeout", (int, float)))
        if "workers" in data:
            cfg.workers = expect("workers", int)
        if "severity" in data:
            overrides = expect("severity", dict)
            _check_rules(list(overrides), source)
            cfg.severity = {k: Severity.parse(str(v)) for k, v in overrides.items()}
    except ValueError as exc:
        if isinstance(exc, ConfigError):
            raise
        raise ConfigError(f"{source}: {exc}") from None
    return cfg


def load(path: str | Path | None = None, cwd: Path | None = None) -> tuple[Config, str | None]:
    """Load configuration. Returns the config and the file it came from."""
    cwd = cwd or Path.cwd()
    if path is not None:
        p = Path(path)
        return _read(p, pyproject=p.name == "pyproject.toml"), str(p)
    for name in DEFAULT_FILES:
        p = cwd / name
        if p.is_file():
            return _read(p, pyproject=False), str(p)
    pyproject = cwd / "pyproject.toml"
    if pyproject.is_file():
        with pyproject.open("rb") as fh:
            try:
                data = tomllib.load(fh)
            except tomllib.TOMLDecodeError as exc:
                raise ConfigError(f"{pyproject}: {exc}") from None
        section = data.get("tool", {}).get("sitepreflight")
        if section is not None:
            return from_mapping(section, str(pyproject)), str(pyproject)
    return Config(), None


def _read(path: Path, pyproject: bool) -> Config:
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from None
    if pyproject:
        data = data.get("tool", {}).get("sitepreflight", {})
    return from_mapping(data, str(path))
