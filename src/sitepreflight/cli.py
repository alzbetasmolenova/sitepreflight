"""Command-line interface."""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .config import Config, ConfigError, check_patterns, load
from .crawler import Options, run
from .models import Report, Severity
from .report import render_json, render_markdown, render_sarif, render_text
from .rules import RULES
from .serve import serve_directory

EXIT_OK, EXIT_ISSUES, EXIT_USAGE = 0, 1, 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="sitepreflight",
        description=(
            "Check a website or a folder of built static files for broken links, "
            "accessibility basics and technical SEO problems."
        ),
        epilog="Exit status: 0 = no issues at or above --fail-on, 1 = issues found, 2 = error.",
    )
    p.add_argument("target", nargs="?", help="URL (http/https) or a directory such as ./dist")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--list-rules", action="store_true", help="list all rules and exit")
    p.add_argument(
        "-f",
        "--format",
        choices=("text", "json", "markdown", "sarif"),
        default="text",
        help="report format (default text); sarif is for GitHub code scanning",
    )
    p.add_argument("-o", "--output", help="write the report to a file instead of stdout")
    p.add_argument(
        "--summary",
        metavar="FILE",
        help="also append a Markdown summary to FILE (e.g. $GITHUB_STEP_SUMMARY)",
    )
    p.add_argument(
        "--fail-on",
        choices=("error", "warning", "notice", "never"),
        help="lowest severity that makes the command fail (default: error)",
    )
    p.add_argument(
        "--ignore",
        action="append",
        default=[],
        metavar="RULE",
        help="ignore a rule; repeat or separate with commas",
    )
    p.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="REGEX",
        help="do not crawl or check URLs matching this regular expression",
    )
    p.add_argument("--max-pages", type=int, help="maximum number of pages to crawl (default 200)")
    p.add_argument(
        "--external",
        action="store_true",
        default=None,
        help="also check links and resources on other sites",
    )
    p.add_argument(
        "--no-resources", action="store_true", help="do not check images, scripts and stylesheets"
    )
    p.add_argument(
        "--ignore-robots",
        action="store_true",
        default=None,
        help="crawl pages disallowed by robots.txt",
    )
    p.add_argument(
        "--no-site-checks",
        action="store_true",
        help="skip robots.txt, sitemap and duplicate-content checks",
    )
    p.add_argument("--timeout", type=float, help="seconds per request (default 10)")
    p.add_argument("--workers", type=int, help="parallel requests (default 8)")
    p.add_argument(
        "--config",
        help="configuration file (default: sitepreflight.toml or "
        "[tool.sitepreflight] in pyproject.toml)",
    )
    p.add_argument("--no-color", action="store_true", help="disable colored output")
    p.add_argument("-q", "--quiet", action="store_true", help="no progress messages")
    return p


def list_rules() -> str:
    width = max(len(r) for r in RULES)
    lines = []
    for category in ("links", "accessibility", "seo", "technical"):
        lines.append(f"{category}:")
        for info in sorted(RULES.values(), key=lambda r: r.id):
            if info.category == category:
                lines.append(f"  {info.id:<{width}}  {info.severity!s:<8} {info.summary}")
        lines.append("")
    return "\n".join(lines)


def merge(cfg: Config, args: argparse.Namespace) -> Config:
    """Command-line options override the configuration file."""
    cfg = dataclasses.replace(cfg)
    if args.fail_on:
        cfg.fail_on = None if args.fail_on == "never" else Severity.parse(args.fail_on)
    ignore = [r.strip() for item in args.ignore for r in item.split(",") if r.strip()]
    unknown = [r for r in ignore if r not in RULES]
    if unknown:
        raise ConfigError(f"unknown rule(s): {', '.join(unknown)} (see --list-rules)")
    cfg.ignore = [*cfg.ignore, *ignore]
    check_patterns(args.exclude, "--exclude")
    cfg.exclude = [*cfg.exclude, *args.exclude]
    for name in ("max_pages", "timeout", "workers", "external"):
        value = getattr(args, name)
        if value is not None:
            setattr(cfg, name, value)
    if args.ignore_robots:
        cfg.respect_robots = False
    if cfg.max_pages < 1 or cfg.workers < 1 or cfg.timeout <= 0:
        raise ConfigError("max-pages, workers and timeout must be positive")
    return cfg


def apply_policy(report: Report, cfg: Config) -> None:
    issues = []
    for issue in report.issues:
        if issue.rule in cfg.ignore:
            continue
        if issue.rule in cfg.severity:
            issue = dataclasses.replace(issue, severity=cfg.severity[issue.rule])
        issues.append(issue)
    report.issues = issues


def _is_url(target: str) -> bool:
    return urlsplit(target).scheme in ("http", "https")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_rules:
        print(list_rules(), end="")
        return EXIT_OK
    if not args.target:
        parser.print_usage(sys.stderr)
        print("sitepreflight: error: a URL or directory is required", file=sys.stderr)
        return EXIT_USAGE

    try:
        cfg, _ = load(args.config)
        cfg = merge(cfg, args)
    except ConfigError as exc:
        print(f"sitepreflight: error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    target = args.target
    is_url = _is_url(target)
    if not is_url and not Path(target).is_dir():
        hint = ""
        if "://" not in target and "." in target and not Path(target).exists():
            hint = f" (did you mean https://{target}?)"
        elif Path(target).is_file():
            hint = " (pass the folder that contains it, not a single file)"
        print(
            f"sitepreflight: error: {target!r} is neither an http(s) URL nor a directory{hint}",
            file=sys.stderr,
        )
        return EXIT_USAGE

    options = Options(
        max_pages=cfg.max_pages,
        external=cfg.external,
        check_resources=not args.no_resources,
        respect_robots=cfg.respect_robots,
        site_checks=not args.no_site_checks,
        workers=cfg.workers,
        timeout=cfg.timeout,
        exclude=cfg.exclude,
        local=not is_url,
    )

    def progress(msg: str) -> None:
        if not args.quiet:
            print(f"… {msg}", file=sys.stderr)

    try:
        server = nullcontext(target) if is_url else serve_directory(target)
        with server as start_url:
            report = run(start_url, options, progress=progress)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except OSError as exc:
        print(f"sitepreflight: error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    apply_policy(report, cfg)

    strip = not is_url  # local server URLs are meaningless to the reader
    label = target if is_url else f"{target} (local directory)"
    if args.format == "json":
        text = render_json(report, strip_origin=strip)
    elif args.format == "sarif":
        text = render_sarif(report, local_root=None if is_url else target)
    elif args.format == "markdown":
        text = render_markdown(report, strip_origin=strip)
    else:
        use_color = (
            not args.no_color
            and not args.output
            and sys.stdout.isatty()
            and "NO_COLOR" not in os.environ
        )
        text = render_text(report, color=use_color, strip_origin=strip, label=label)

    try:
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        if args.summary:
            with open(args.summary, "a", encoding="utf-8") as fh:
                fh.write(render_markdown(report, strip_origin=strip))
    except OSError as exc:
        print(f"sitepreflight: error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    worst = report.worst()
    if cfg.fail_on is not None and worst is not None and worst >= cfg.fail_on:
        return EXIT_ISSUES
    return EXIT_OK
