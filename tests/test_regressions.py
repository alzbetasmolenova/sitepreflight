"""Regression tests for problems found in review (one test per problem)."""

import json
import os

from conftest import page

from sitepreflight.cli import main
from sitepreflight.crawler import Options, normalize, run
from sitepreflight.dom import parse_html
from sitepreflight.fetch import to_uri
from sitepreflight.rules import Page, run_page_checks


def rules_of(report):
    return sorted(i.rule for i in report.issues)


def test_start_url_redirecting_to_another_origin_is_followed(server):
    # e.g. http -> https or example.com -> www.example.com
    port = server.url.rsplit(":", 1)[1]
    server.routes["/"] = (302, {"Location": f"http://localhost:{port}/home"}, b"")
    server.html("/home", page('<a href="/missing">x</a><img src="/nope.png" alt="n">'))
    report = run(server.url + "/", Options(site_checks=False))
    assert report.start_url == f"http://localhost:{port}/home"
    assert report.pages == [f"http://localhost:{port}/home"]
    assert rules_of(report) == ["broken-link", "broken-resource"]


def test_redirect_loop_is_reported(server):
    server.html("/", page('<a href="/loop">loop</a>'))
    server.routes["/loop"] = (302, {"Location": "/loop"}, b"")
    report = run(server.url + "/", Options(site_checks=False))
    assert rules_of(report) == ["broken-link"]
    assert "redirect loop" in report.issues[0].message


def test_invalid_and_ipv6_urls_do_not_crash(server):
    server.html(
        "/",
        page(
            '<a href="http://[::1]:9/x">v6</a>'
            '<a href="http://example.com:abc/">bad port</a>'
            '<a href="http://[::1/">bad host</a>'
        ),
    )
    report = run(server.url + "/", Options(site_checks=False))
    messages = [i.message for i in report.issues]
    assert sum("invalid URL" in m for m in messages) == 2
    assert normalize("http://[::1]:8080/x") == "http://[::1]:8080/x"


def test_urls_with_spaces_and_non_ascii_characters(server):
    server.html("/", page('<a href="/my page.html">a</a><a href="/café.html">b</a>'))
    server.html("/my%20page.html", page())
    server.html("/caf%C3%A9.html", page())
    report = run(server.url + "/", Options(site_checks=False))
    assert report.issues == []
    assert to_uri("http://bücher.example/ä b?q=ü") == (
        "http://xn--bcher-kva.example/%C3%A4%20b?q=%C3%BC"
    )


def test_invalid_exclude_pattern_is_a_usage_error(capsys, tmp_path, monkeypatch):
    assert main(["-q", str(tmp_path), "--exclude", "("]) == 2
    assert "invalid exclude pattern" in capsys.readouterr().err
    (tmp_path / "sitepreflight.toml").write_text('exclude = ["("]')
    monkeypatch.chdir(tmp_path)
    assert main(["-q", str(tmp_path)]) == 2


def test_robots_respected_without_site_checks(server):
    server.html("/", page('<a href="/private/">p</a>'))
    server.html("/private/", page())
    server.routes["/robots.txt"] = (
        200,
        {"Content-Type": "text/plain"},
        b"User-agent: *\nDisallow: /private/\n",
    )
    report = run(server.url + "/", Options(site_checks=False))
    assert report.pages == [server.url + "/"]


def test_directory_without_index_is_not_a_page(tmp_path, capsys):
    (tmp_path / "img").mkdir()
    (tmp_path / "index.html").write_text(page('<a href="/img/">images</a>'))
    out = tmp_path / "r.json"
    main(["-q", str(tmp_path), "--no-site-checks", "-f", "json", "-o", str(out)])
    data = json.loads(out.read_text())
    assert [i["rule"] for i in data["issues"]] == ["broken-link"]
    assert data["pages"] == ["/"]  # local server address is not exposed in JSON


def test_local_mode_uses_local_sitemap_and_allows_canonical(tmp_path, capsys):
    canonical = '<link rel="canonical" href="https://www.example.com/">'
    (tmp_path / "index.html").write_text(page(head=canonical))
    (tmp_path / "extra.html").write_text(
        page(
            title="Another reasonable title",
            description="A second, different description that is also long enough to pass.",
        )
    )
    (tmp_path / "robots.txt").write_text("Sitemap: https://www.example.com/sitemap.xml\n")
    (tmp_path / "sitemap.xml").write_text(
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://www.example.com/extra.html</loc></url></urlset>"
    )
    out = tmp_path / "r.json"
    env = os.environ.copy()
    try:
        # Make any accidental network request fail loudly.
        os.environ["HTTPS_PROXY"] = os.environ["HTTP_PROXY"] = "http://127.0.0.1:9"
        # GitHub runners set no NO_PROXY; the local server must work without it.
        for name in ("NO_PROXY", "no_proxy"):
            os.environ.pop(name, None)
        code = main(["-q", str(tmp_path), "-f", "json", "-o", str(out)])
    finally:
        os.environ.clear()
        os.environ.update(env)
    data = json.loads(out.read_text())
    assert data["issues"] == [], data["issues"]
    assert sorted(data["pages"]) == ["/", "/extra.html"]
    assert code == 0


def test_template_and_hidden_content_is_ignored():
    html = page(
        '<template><a href="/{{slug}}"><img src="/{{img}}"></a><input></template>'
        '<div hidden><input><img src="x.png"></div>'
        '<div aria-hidden="true"><iframe src="/x"></iframe></div>'
    )
    issues = run_page_checks(Page("http://e.test/", parse_html(html)))
    assert issues == []


def test_links_inside_template_are_not_checked(server):
    server.html("/", page('<template><a href="/{{slug}}">x</a></template>'))
    assert run(server.url + "/", Options(site_checks=False)).issues == []


def test_loopback_requests_bypass_configured_proxy(monkeypatch, tmp_path):
    """Regression: with HTTP_PROXY set and no NO_PROXY, checking a local
    directory failed with "Connection refused" (seen on GitHub runners)."""
    from sitepreflight.fetch import Fetcher, _is_loopback
    from sitepreflight.serve import serve_directory

    assert _is_loopback("http://127.0.0.1:8000/")
    assert _is_loopback("http://localhost/")
    assert not _is_loopback("https://example.com/")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    (tmp_path / "index.html").write_text("<!doctype html><title>x</title>")
    with serve_directory(tmp_path) as base:
        assert Fetcher().fetch(base).status == 200
