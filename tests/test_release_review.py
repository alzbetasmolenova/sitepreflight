"""Tests for issues fixed in the pre-release review of every rule."""

import json
import os
from pathlib import Path

import pytest
from conftest import SITE, page

from sitepreflight.cli import main
from sitepreflight.crawler import Options, run
from sitepreflight.dom import parse_html
from sitepreflight.models import Response
from sitepreflight.rules import RULES, Page, run_page_checks
from sitepreflight.serve import file_for_path


def rules_for(html):
    return sorted(i.rule for i in run_page_checks(Page("http://e.test/", parse_html(html))))


# -- accessibility -------------------------------------------------------------


def test_area_alt_names_the_link():
    body = '<img src="m.png" alt="Map" usemap="#m"><map name="m">{}</map>'
    assert rules_for(page(body.format('<area href="/a" alt="North" shape="rect">'))) == []
    assert rules_for(page(body.format('<area href="/a" shape="rect">'))) == ["link-name-missing"]


def test_iframe_named_by_aria_labelledby():
    ok = '<h2 id="t">Opening hours map</h2><iframe src="/m" aria-labelledby="t"></iframe>'
    assert rules_for(page(ok)) == []
    assert rules_for(page('<iframe src="/m" aria-labelledby="nope"></iframe>')) == [
        "iframe-title-missing"
    ]


@pytest.mark.parametrize("lang", ["en", "sk", "en-US", "zh-Hant-TW", "de-CH-1996", "x-klingon"])
def test_valid_lang(lang):
    assert rules_for(page(lang=lang)) == []


@pytest.mark.parametrize("lang", ["en_US", "english", "e", "en-", "123"])
def test_invalid_lang(lang):
    assert rules_for(page(lang=lang)) == ["html-lang-invalid"]


def test_every_accessibility_rule_links_to_wcag():
    for info in RULES.values():
        if info.category == "accessibility" and info.id not in ("duplicate-id",):
            assert info.reference.startswith("https://www.w3.org/WAI/WCAG22/"), info.id


# -- HTTP behaviour ----------------------------------------------------------------


def test_x_robots_tag_noindex(server):
    body = page().encode()
    server.routes["/"] = (200, {"Content-Type": "text/html", "X-Robots-Tag": "noindex"}, body)
    report = run(server.url + "/", Options(site_checks=False))
    assert [(i.rule, i.message) for i in report.issues] == [
        ("noindex", "X-Robots-Tag header: noindex.")
    ]


def test_html_answer_for_robots_txt_is_not_a_robots_file(server):
    # Single-page apps often answer every path with index.html.
    server.html("/", page())
    server.html("/robots.txt", page())
    rules = [i.rule for i in run(server.url + "/").issues]
    assert "robots-txt-missing" in rules


def test_head_404_is_confirmed_with_get(server):
    server.html("/", page('<a href="/file.zip">zip</a>'))

    def head_broken(method):
        if method == "HEAD":
            return 404, {}, b""
        return 200, {"Content-Type": "application/zip"}, b"PK"

    server.routes["/file.zip"] = head_broken
    assert run(server.url + "/", Options(site_checks=False)).issues == []


def test_rate_limited_external_links_are_not_reported(server):
    other = server.url.replace("127.0.0.1", "localhost")  # different origin, same server
    server.html("/", page(f'<a href="{other}/limited">x</a><a href="{other}/gone">y</a>'))
    server.html("/limited", "slow down", status=429)
    server.html("/gone", "gone", status=410)
    report = run(server.url + "/", Options(site_checks=False, external=True))
    assert [i.message for i in report.issues] == [f"{other}/gone -> HTTP 410."]


def test_meta_charset_is_used_when_header_has_none():
    body = '<meta charset="windows-1250"><p>Žltý kôň</p>'.encode("cp1250")
    resp = Response("u", "u", 200, "text/html", body)
    assert "Žltý kôň" in resp.text()


# -- CLI ----------------------------------------------------------------------------


def test_helpful_error_for_missing_scheme(capsys):
    assert main(["example.com"]) == 2
    assert "did you mean https://example.com?" in capsys.readouterr().err


def test_helpful_error_for_single_file(capsys):
    assert main([str(SITE / "index.html")]) == 2
    assert "pass the folder" in capsys.readouterr().err


def test_sarif_output_points_at_files(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(SITE.parent)
    out = tmp_path / "r.sarif"
    assert main(["-q", "site", "-f", "sarif", "-o", str(out)]) == 1
    sarif = json.loads(out.read_text())
    run_ = sarif["runs"][0]
    assert sarif["version"] == "2.1.0"
    assert {r["id"] for r in run_["tool"]["driver"]["rules"]} == set(RULES)
    by_rule = {}
    for result in run_["results"]:
        loc = result["locations"][0]["physicalLocation"]
        by_rule.setdefault(result["ruleId"], []).append(
            (loc["artifactLocation"]["uri"], loc["region"]["startLine"], result["level"])
        )
        assert run_["tool"]["driver"]["rules"][result["ruleIndex"]]["id"] == result["ruleId"]
    assert ("site/index.html", 16, "error") in by_rule["broken-link"]
    assert ("site/blog/index.html", 2, "error") in by_rule["html-lang-missing"]
    assert by_rule["redirected-link"][0][2] == "note"

    schema_path = os.environ.get("SARIF_SCHEMA")
    if schema_path:  # CI downloads the official schema and validates against it
        jsonschema = pytest.importorskip("jsonschema")
        jsonschema.validate(sarif, json.loads(Path(schema_path).read_text()))


def test_file_for_path(tmp_path):
    (tmp_path / "blog").mkdir()
    (tmp_path / "index.html").write_text("x")
    (tmp_path / "about.html").write_text("x")
    (tmp_path / "blog" / "index.html").write_text("x")
    assert file_for_path(tmp_path, "/") == tmp_path / "index.html"
    assert file_for_path(tmp_path, "/about") == tmp_path / "about.html"
    assert file_for_path(tmp_path, "/about.html") == tmp_path / "about.html"
    assert file_for_path(tmp_path, "/blog/") == tmp_path / "blog" / "index.html"
    assert file_for_path(tmp_path, "/blog") == tmp_path / "blog" / "index.html"
    assert file_for_path(tmp_path, "/missing") is None
    assert file_for_path(tmp_path, "/../../etc/passwd") is None


def _ipv6_available() -> bool:
    import socket

    if not socket.has_ipv6:
        return False
    try:
        with socket.socket(socket.AF_INET6) as s:
            s.bind(("::1", 0))
        return True
    except OSError:
        return False


@pytest.mark.skipif(not _ipv6_available(), reason="IPv6 loopback not available")
def test_crawl_over_ipv6(tmp_path):
    import socket
    import threading
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    class V6Server(ThreadingHTTPServer):
        address_family = socket.AF_INET6

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    (tmp_path / "index.html").write_text(page('<a href="/a.html">a</a><a href="/gone">x</a>'))
    (tmp_path / "a.html").write_text(page("<p>a</p>", title="Second reasonable title"))
    server = V6Server(("::1", 0), partial(Quiet, directory=str(tmp_path)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://[::1]:{server.server_address[1]}"
        report = run(base + "/", Options(site_checks=False))
        assert sorted(report.pages) == [base + "/", base + "/a.html"]
        assert [i.message for i in report.issues] == ["/gone -> HTTP 404."]
    finally:
        server.shutdown()
        server.server_close()


# -- second review ---------------------------------------------------------------

from sitepreflight.rules import parse_srcset  # noqa: E402


@pytest.mark.parametrize(
    "markup",
    [
        '<base href="http://[bad/">',
        '<a href="http://localhost:99999/x">port</a>',
        '<a href="http://[bad/x">ipv6</a>',
    ],
)
def test_malformed_urls_in_pages_do_not_crash(server, markup):
    server.html("/", page(markup))
    run(server.url + "/", Options(site_checks=False))  # must not raise


def test_malformed_sitemap_and_robots_urls_do_not_crash(server):
    server.html("/", page())
    server.routes["/robots.txt"] = (
        200,
        {"Content-Type": "text/plain"},
        b"User-agent: *\nSitemap: http://[bad/sitemap.xml\nSitemap: /sitemap.xml\n",
    )
    server.routes["/sitemap.xml"] = (
        200,
        {"Content-Type": "application/xml"},
        b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        b"<url><loc>http://[bad/x</loc></url>"
        b"<url><loc>http://localhost:99999/x</loc></url></urlset>",
    )
    report = run(server.url + "/")
    assert "sitemap-missing" not in [i.rule for i in report.issues]


@pytest.mark.parametrize(
    ("srcset", "urls"),
    [
        ("a.png 1x, b.png 2x", ["a.png", "b.png"]),
        ("a.png 1x,b.png 2x", ["a.png", "b.png"]),
        ("a.png,b.png 2x", ["a.png,b.png"]),  # per the HTML spec, one URL
        ("data:image/gif;base64,R0lGOD,lh 1x", ["data:image/gif;base64,R0lGOD,lh"]),
        (
            "https://cdn.test/upload/w_800,h_600/s.jpg 2x, /s.jpg 1x",
            ["https://cdn.test/upload/w_800,h_600/s.jpg", "/s.jpg"],
        ),
        ("  a.png  800w ,  b.png 1600w  ", ["a.png", "b.png"]),
        ("", []),
    ],
)
def test_parse_srcset(srcset, urls):
    assert parse_srcset(srcset) == urls


def test_tracking_snippets_in_noscript_and_inline_hidden_are_ignored():
    html = page(
        '<noscript><iframe src="https://www.googletagmanager.com/ns.html" height="0"'
        ' width="0" style="display:none;visibility:hidden"></iframe></noscript>'
        '<noscript><img height="1" width="1" src="https://px.test/tr"></noscript>'
        '<div style="display: none"><img src="/x.png"></div>'
    )
    assert rules_for(html) == []


@pytest.mark.parametrize(
    "markup",
    [
        '<label for="q"><img src="s.svg" alt="Search"></label><input id="q">',
        '<span id="l"><img src="s.svg" alt="Search"></span><input aria-labelledby="l">',
        '<a href="/"><svg role="img" aria-labelledby="t1"><text id="t1">Home</text></svg></a>',
        '<input type="image" src="go.png" aria-label="Search">',
        '<img src="logo.png" aria-label="Logo">',
        '<img src="logo.png" title="Logo">',
        '<label><input placeholder="Email"></label>',
    ],
)
def test_valid_accessible_names(markup):
    assert rules_for(page(markup)) == []


def test_svg_title_is_not_the_page_title(server):
    icon = '<svg><title>Menu icon</title><path d="M0 0"/></svg>'
    server.html("/", page(f'<a href="/b">b</a>{icon}', title=""))
    server.html("/b", page(icon, title=""))
    rules = [i.rule for i in run(server.url + "/", Options(site_checks=False)).issues]
    assert "title-duplicate" not in rules
    assert rules.count("title-missing") == 2


@pytest.mark.parametrize("content", ["none", "NOINDEX, nofollow", "noindex"])
def test_robots_none_means_noindex(content):
    assert rules_for(page(f'<meta name="robots" content="{content}">')) == ["noindex"]


def test_robots_index_is_fine():
    assert (
        rules_for(page('<meta name="robots" content="index, follow, max-image-preview:none">'))
        == []
    )


def test_sarif_uris_are_percent_encoded(tmp_path, monkeypatch):
    (tmp_path / "sub dir").mkdir()
    (tmp_path / "sub dir" / "index.html").write_text(page('<img src="x.png">'))
    (tmp_path / "index.html").write_text(page('<a href="sub%20dir/">s</a>'))
    out = tmp_path / "r.sarif"
    monkeypatch.chdir(tmp_path)
    main(["-q", ".", "-f", "sarif", "-o", str(out)])
    results = json.loads(out.read_text())["runs"][0]["results"]
    uris = {r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for r in results}
    assert "sub%20dir/index.html" in uris
    assert all(" " not in u for u in uris)
    site_wide = [r for r in results if r["ruleId"] == "robots-txt-missing"]
    assert "region" not in site_wide[0]["locations"][0]["physicalLocation"]


def test_aria_heading_counts_in_outline():
    assert rules_for(page('<div role="heading" aria-level="2">X</div><h3>Y</h3>')) == []
    issues = run_page_checks(
        Page(
            "http://e.test/",
            parse_html(page('<div role="heading" aria-level="2">X</div><h4>Y</h4>')),
        )
    )
    assert [i.message for i in issues] == [
        '<h4> follows role="heading" level 2; level 3 is skipped.'
    ]


def test_action_arguments_are_split_like_a_shell():
    from sitepreflight.action import action_argv

    env = {
        "SITEPREFLIGHT_TARGET": "./dist",
        "SITEPREFLIGHT_ARGS": "--exclude '/blog/page/' --ignore \"a,b\" $(touch pwned)",
        "GITHUB_STEP_SUMMARY": "/tmp/summary.md",
    }
    assert action_argv(env) == [
        "./dist",
        "--summary",
        "/tmp/summary.md",
        "--exclude",
        "/blog/page/",
        "--ignore",
        "a,b",
        "$(touch",
        "pwned)",
    ]
    assert action_argv({}) == ["."]


def test_unreachable_site_reports_only_the_error(server):
    server.html("/", "down", status=503)
    report = run(server.url + "/")
    assert [i.rule for i in report.issues] == ["http-error"]
