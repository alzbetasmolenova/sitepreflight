"""Render a :class:`Report` as text, JSON or Markdown."""

from __future__ import annotations

import json
from collections import defaultdict
from urllib.parse import quote, unquote, urlsplit

from . import __version__
from .models import Issue, Report, Severity
from .rules import RULES

COLORS = {Severity.ERROR: "\033[31m", Severity.WARNING: "\033[33m", Severity.NOTICE: "\033[36m"}
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"


def _display_url(url: str, root: str, strip_origin: bool) -> str:
    if strip_origin:
        parts = urlsplit(url)
        root_parts = urlsplit(root)
        if parts.netloc == root_parts.netloc:
            return parts.path + (f"?{parts.query}" if parts.query else "")
    return url


def _summary(report: Report) -> str:
    counts = [
        f"{report.count(s)} {s}{'s' if report.count(s) != 1 else ''}"
        for s in (Severity.ERROR, Severity.WARNING, Severity.NOTICE)
    ]
    return ", ".join(counts)


def _by_page(issues: list[Issue]) -> dict[str, list[Issue]]:
    grouped: dict[str, list[Issue]] = defaultdict(list)
    for issue in issues:
        grouped[issue.url].append(issue)
    return grouped


def render_text(
    report: Report, color: bool = False, strip_origin: bool = False, label: str | None = None
) -> str:
    def c(text: str, code: str) -> str:
        return f"{code}{text}{RESET}" if color else text

    lines = [
        c(f"sitepreflight {__version__}", BOLD) + f": {label or report.start_url}",
        f"{len(report.pages)} page(s) crawled, {report.checked_links} unique link(s) found "
        f"in {report.duration:.1f}s",
        "",
    ]
    for url, issues in _by_page(report.issues).items():
        lines.append(c(_display_url(url, report.start_url, strip_origin), BOLD))
        for issue in issues:
            sev = c(f"{issue.severity!s:<8}", COLORS[issue.severity])
            where = f"line {issue.line}" if issue.line else ""
            lines.append(f"  {sev} {issue.rule:<28} {where:<10} {issue.message}")
            if issue.context:
                lines.append(f"  {'':8} {'':28} {'':10} {c(issue.context, DIM)}")
        lines.append("")
    if report.skipped:
        lines.append(
            f"Note: {len(report.skipped)} page(s) were not crawled because of --max-pages."
        )
    lines.append(("Summary: " + _summary(report)) if report.issues else "No issues found.")
    return "\n".join(lines) + "\n"


def render_json(report: Report, strip_origin: bool = False) -> str:
    def u(url: str) -> str:
        return _display_url(url, report.start_url, strip_origin)

    issues = []
    for issue in report.issues:
        d = issue.to_dict()
        d["url"] = u(issue.url)
        issues.append(d)
    data = {
        "tool": "sitepreflight",
        "version": __version__,
        "start_url": u(report.start_url),
        "pages": [u(p) for p in report.pages],
        "skipped": [u(p) for p in report.skipped],
        "checked_links": report.checked_links,
        "duration_seconds": round(report.duration, 3),
        "summary": {str(s): report.count(s) for s in Severity},
        "issues": issues,
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


SARIF_LEVEL = {Severity.ERROR: "error", Severity.WARNING: "warning", Severity.NOTICE: "note"}


def render_sarif(report: Report, local_root: str | None = None) -> str:
    """SARIF 2.1.0, e.g. for GitHub code scanning.

    When a local directory was checked, results point at the HTML files
    (relative to the current directory) so that code scanning can show them
    on the right lines. For live sites the location is the page URL.
    """
    from pathlib import Path

    from .serve import file_for_path

    rule_ids = sorted({i.rule for i in report.issues} | set(RULES))
    index = {rule_id: n for n, rule_id in enumerate(rule_ids)}
    rules = []
    for rule_id in rule_ids:
        info = RULES[rule_id]
        entry: dict = {
            "id": rule_id,
            "name": rule_id,
            "shortDescription": {"text": info.summary},
            "defaultConfiguration": {"level": SARIF_LEVEL[info.severity]},
            "properties": {"tags": [info.category]},
        }
        if info.reference:
            entry["helpUri"] = info.reference
        rules.append(entry)

    cwd = Path.cwd()
    results = []
    for issue in report.issues:
        uri = issue.url
        found = None
        if local_root is not None:
            path = urlsplit(issue.url).path or "/"
            found = file_for_path(local_root, path)
            if found is not None:
                try:
                    uri = quote(found.relative_to(cwd).as_posix())
                except ValueError:
                    uri = found.as_uri()
            else:  # site-wide findings such as a missing robots.txt
                uri = quote((Path(local_root) / unquote(path).lstrip("/")).as_posix())
        location: dict = {"physicalLocation": {"artifactLocation": {"uri": uri}}}
        if issue.line or found is not None:
            location["physicalLocation"]["region"] = {"startLine": issue.line or 1}
        message = issue.message + (f" {issue.context}" if issue.context else "")
        results.append(
            {
                "ruleId": issue.rule,
                "ruleIndex": index[issue.rule],
                "level": SARIF_LEVEL[issue.severity],
                "message": {"text": message},
                "locations": [location],
            }
        )

    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "sitepreflight",
                        "version": __version__,
                        "semanticVersion": __version__,
                        "informationUri": "https://github.com/alzbetasmolenova/sitepreflight",
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(sarif, indent=2, ensure_ascii=False) + "\n"


def _md_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("|", "\\|")
        .replace("\n", " ")
    )


def render_markdown(report: Report, strip_origin: bool = False) -> str:
    """Markdown suitable for a pull-request comment or $GITHUB_STEP_SUMMARY."""
    icon = {Severity.ERROR: "🔴", Severity.WARNING: "🟡", Severity.NOTICE: "🔵"}
    out = [
        "## sitepreflight report",
        "",
        f"**{len(report.pages)}** page(s) checked · "
        + " · ".join(f"{icon[s]} {report.count(s)} {s}" for s in reversed(Severity)),
        "",
    ]
    if not report.issues:
        out.append("No issues found. ✅")
        return "\n".join(out) + "\n"

    by_rule: dict[str, list[Issue]] = defaultdict(list)
    for issue in report.issues:
        by_rule[issue.rule].append(issue)
    out += ["| Rule | Severity | Count | Description |", "| --- | --- | ---: | --- |"]
    for rule_id, issues in sorted(by_rule.items(), key=lambda kv: (-kv[1][0].severity, kv[0])):
        info = RULES.get(rule_id)
        out.append(
            f"| `{rule_id}` | {icon[issues[0].severity]} {issues[0].severity} | {len(issues)} | "
            f"{_md_escape(info.summary) if info else ''} |"
        )
    out += ["", "<details><summary>All issues</summary>", ""]
    for url, issues in _by_page(report.issues).items():
        out.append(f"**{_md_escape(_display_url(url, report.start_url, strip_origin))}**")
        out.append("")
        for issue in issues:
            where = f" (line {issue.line})" if issue.line else ""
            out.append(
                f"- {icon[issue.severity]} `{issue.rule}`{where}: {_md_escape(issue.message)}"
            )
        out.append("")
    out.append("</details>")
    return "\n".join(out) + "\n"
