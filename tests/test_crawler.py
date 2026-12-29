from conftest import page

from sitepreflight.crawler import Options, normalize, run


def by_rule(report):
    out = {}
    for i in report.issues:
        out.setdefault(i.rule, []).append(i)
    return out


# -- the sample site in tests/site --------------------------------------------


def test_sample_site_finds_expected_problems(site_url):
    report = run(site_url)
    rules = by_rule(report)
    path = lambda u: u.replace(site_url.rstrip("/"), "")  # noqa: E731

    assert sorted(path(p) for p in report.pages) == [
        "/",
        "/about",
        "/blog/",
        "/clean.html",
        "/orphan.html",
    ]
    assert {path(i.url): i.message for i in rules["broken-link"]} == {
        "/": "/menu.html -> HTTP 404.",
        "/orphan.html": "/old-page.html -> HTTP 404.",
    }
    assert sorted(i.message for i in rules["broken-resource"]) == [
        "/favicon.ico -> HTTP 404.",
        "/img/missing.png -> HTTP 404.",
    ]
    assert [i.message for i in rules["broken-anchor"]] == [
        "/about#owners: no element with id or name 'owners'."
    ]
    assert [i.message for i in rules["redirected-link"]] == ["/blog redirects to /blog/."]
    # The orphan page is only reachable through the sitemap.
    assert any(p.endswith("/orphan.html") for p in report.pages)
    # Robots.txt and the sitemap exist, so no site notices.
    assert "robots-txt-missing" not in rules and "sitemap-missing" not in rules
    # /about and /about.html are the same file: no duplicate-title noise.
    assert "title-duplicate" not in rules
    assert len(rules["meta-description-duplicate"]) == 2
    # External links are not checked by default.
    assert "broken-external-link" not in rules
    # The clean page and fragments that exist produce no issues.
    assert not [i for i in report.issues if i.url.endswith("/clean.html")]


def test_issue_locations_point_at_source(site_url):
    report = run(site_url)
    issue = next(i for i in report.issues if i.rule == "broken-link" and "menu" in i.message)
    assert issue.line == 16
    assert issue.context == '<a href="/menu.html">'


def test_max_pages_limits_crawl(site_url):
    report = run(site_url, Options(max_pages=2))
    assert len(report.pages) == 2
    assert report.skipped


def test_exclude_pattern(site_url):
    report = run(site_url, Options(exclude=[r"/blog"]))
    assert not any("/blog" in p for p in report.pages)
    assert not any("/blog" in i.message for i in report.issues)


def test_external_links_checked_on_request(site_url):
    report = run(site_url, Options(external=True, timeout=3))
    issues = by_rule(report)["broken-external-link"]
    assert [i.message.split(" -> ")[0] for i in issues] == ["https://external.invalid/"]


# -- behaviour against a scripted server --------------------------------------


def test_robots_disallow_is_respected(server):
    server.html("/", page('<a href="/private/">p</a><a href="/public">q</a>'))
    server.html("/private/", page("<img src=x>"))
    server.html("/public", page())
    server.routes["/robots.txt"] = (
        200,
        {"Content-Type": "text/plain"},
        b"User-agent: *\nDisallow: /private/\n",
    )
    report = run(server.url + "/")
    assert sorted(report.pages) == [server.url + "/", server.url + "/public"]
    assert "robots-txt-missing" not in by_rule(report)
    assert by_rule(report)["sitemap-missing"]

    report = run(server.url + "/", Options(respect_robots=False))
    assert server.url + "/private/" in report.pages


def test_head_not_allowed_falls_back_to_get(server):
    server.html("/", page('<a href="/doc.pdf">pdf</a>'))

    def no_head(method):
        if method == "HEAD":
            return 405, {}, b""
        return 200, {"Content-Type": "application/pdf"}, b"%PDF"

    server.routes["/doc.pdf"] = no_head
    report = run(server.url + "/", Options(site_checks=False))
    assert report.issues == []
    assert ("GET", "/doc.pdf") in server.requests


def test_server_errors_and_failing_start_page(server):
    server.html("/", page('<a href="/boom">x</a>'))
    server.html("/boom", "oops", status=500)
    report = run(server.url + "/", Options(site_checks=False))
    assert [i.message for i in report.issues] == ["/boom -> HTTP 500."]

    report = run(server.url + "/missing", Options(site_checks=False))
    assert [i.rule for i in report.issues] == ["http-error"]
    assert report.pages == []


def test_unreachable_host_is_reported_not_raised():
    report = run("http://127.0.0.1:9/", Options(site_checks=False, timeout=2))
    assert [i.rule for i in report.issues] == ["http-error"]
    assert "request failed" in report.issues[0].message


def test_redirect_to_other_site_is_not_crawled(server):
    server.html("/", page('<a href="/out">out</a>'))
    server.routes["/out"] = (302, {"Location": "http://127.0.0.1:9/elsewhere"}, b"")
    report = run(server.url + "/", Options(site_checks=False, timeout=2))
    assert report.pages == [server.url + "/"]


def test_duplicate_titles_across_pages(server):
    server.html("/", page('<a href="/a">a</a>', title="Same title for both"))
    server.html("/a", page("<p>different</p>", title="Same title for both"))
    rules = by_rule(run(server.url + "/"))
    assert len(rules["title-duplicate"]) == 2
    # Site checks (duplicates, robots.txt, sitemap) can be switched off.
    assert "title-duplicate" not in by_rule(run(server.url + "/", Options(site_checks=False)))


def test_base_href_and_relative_links(server):
    server.html("/", page('<a href="docs/">docs</a>'))
    server.html("/docs/", page('<a href="intro">Intro</a>', head='<base href="/guide/">'))
    server.html("/guide/intro", page("<p>intro</p>"))
    report = run(server.url + "/", Options(site_checks=False))
    assert report.issues == []
    assert server.url + "/guide/intro" in report.pages


def test_skips_non_http_links(server):
    server.html(
        "/",
        page(
            '<a href="mailto:a@b.c">m</a><a href="tel:1">t</a><a href="javascript:void(0)">j</a>'
            '<a href="#">top</a><a href="#top">top</a>'
        ),
    )
    report = run(server.url + "/", Options(site_checks=False))
    assert report.issues == []


def test_non_utf8_charset(server):
    body = page("<p>Žltý kôň</p>").encode("cp1250")
    server.routes["/"] = (200, {"Content-Type": "text/html; charset=windows-1250"}, body)
    report = run(server.url + "/", Options(site_checks=False))
    assert report.issues == []


def test_normalize():
    assert normalize("HTTP://Example.COM:80/a#frag") == "http://example.com/a"
    assert normalize("https://example.com:443") == "https://example.com/"
    assert normalize("https://example.com:8443/x?y=1") == "https://example.com:8443/x?y=1"
