import pytest
from conftest import page

from sitepreflight.dom import parse_html
from sitepreflight.rules import RULES, Page, run_page_checks


def rules_for(html: str, url: str = "http://example.test/") -> list[str]:
    return sorted(i.rule for i in run_page_checks(Page(url, parse_html(html))))


def test_clean_page_has_no_issues():
    assert rules_for(page("<p>Hello <a href='/x'>link</a></p>")) == []


@pytest.mark.parametrize(
    ("html", "rule"),
    [
        (page(title=""), "title-missing"),
        (page(title="Hi"), "title-length"),
        (page(title="x" * 61), "title-length"),
        (page(lang=""), "html-lang-missing"),
        (
            "<html lang=en><title>A reasonable page title</title><h1>x</h1></html>",
            "meta-description-missing",
        ),
        (
            "<html lang=en><title>A reasonable page title</title><h1>x</h1></html>",
            "viewport-missing",
        ),
        (page(description="short"), "meta-description-length"),
        (page(head='<meta name="robots" content="noindex, follow">'), "noindex"),
        (page(viewport="width=device-width, maximum-scale=1"), "viewport-zoom-disabled"),
        (page(viewport="width=device-width,user-scalable=0"), "viewport-zoom-disabled"),
        (page(head='<meta name="viewport" content="user-scalable=no">'), "viewport-zoom-disabled"),
        (page(head='<link rel="canonical" href="/relative">'), "canonical-invalid"),
        (page(head='<link rel="canonical" href="https://other.test/">'), "canonical-invalid"),
        (page("<h1>Second</h1>"), "h1-multiple"),
        (page("<h3>Skipped h2</h3>"), "heading-order"),
        (page('<img src="a.png">'), "img-alt-missing"),
        (page('<input type="text">'), "form-label-missing"),
        (page("<select><option>1</option></select>"), "form-label-missing"),
        (page("<textarea></textarea>"), "form-label-missing"),
        (page('<input type="image" src="go.png">'), "form-label-missing"),
        (page('<a href="/"></a>'), "link-name-missing"),
        (page('<a href="/"><img src="x.png" alt=""></a>'), "link-name-missing"),
        (page('<a href="/"><span aria-hidden="true">→</span></a>'), "link-name-missing"),
        (page("<button></button>"), "button-name-missing"),
        (page('<input type="button">'), "button-name-missing"),
        (page('<iframe src="/x"></iframe>'), "iframe-title-missing"),
        (page('<p id="a"></p><p id="a"></p>'), "duplicate-id"),
        (page('<div tabindex="2"></div>'), "tabindex-positive"),
    ],
)
def test_rule_detects_problem(html, rule):
    assert rule in rules_for(html)


@pytest.mark.parametrize(
    "body",
    [
        '<img src="a.png" alt="">',  # decorative image
        '<img src="a.png" role="presentation">',
        '<img src="a.png" aria-hidden="true">',
        '<label for="q">Search</label><input id="q">',
        '<label>Search <input name="q"></label>',
        '<input aria-label="Search">',
        '<span id="lbl">Search</span><input aria-labelledby="lbl">',
        '<input placeholder="Search">',
        '<input type="hidden" name="token">',
        '<input type="submit">',
        '<input type="image" src="go.png" alt="Go">',
        '<a href="/"><img src="logo.png" alt="Home"></a>',
        '<a href="/" aria-label="Home"><svg></svg></a>',
        '<a href="/"><svg><title>Home</title></svg></a>',
        '<a href="/" title="Home"><i class="icon"></i></a>',
        "<a name='anchor'></a>",  # no href: not a link
        '<button aria-label="Close">x</button>',
        '<button><img src="x.png" alt="Close"></button>',
        '<iframe src="/x" title="Map"></iframe>',
        '<div tabindex="0"></div><div tabindex="-1"></div>',
        "<h2>a</h2><h3>b</h3><h2>c</h2><h3>d</h3>",
        "<div hidden><h4>not rendered</h4></div>",
    ],
)
def test_valid_markup_is_not_flagged(body):
    assert rules_for(page(body)) == []


def test_viewport_zoom_allowed_when_max_scale_high():
    html = page(viewport="width=device-width, maximum-scale=5")
    assert "viewport-zoom-disabled" not in rules_for(html)


def test_mixed_content_only_on_https():
    body = '<img src="http://cdn.test/a.png" alt="a"><script src="http://cdn.test/a.js"></script>'
    head = '<link rel="stylesheet" href="http://cdn.test/a.css">'
    assert rules_for(page(body, head), "http://example.test/") == []
    issues = [
        i for i in run_page_checks(Page("https://example.test/", parse_html(page(body, head))))
    ]
    assert sorted(i.message for i in issues if i.rule == "mixed-content") == [
        "Insecure resource http://cdn.test/a.css.",
        "Insecure resource http://cdn.test/a.js.",
        "Insecure resource http://cdn.test/a.png.",
    ]


def test_issue_has_line_and_context():
    html = (
        "<html lang=en>\n<head><title>A reasonable page title</title></head>\n"
        "<body>\n<img src=x.png>"
    )
    issue = next(
        i
        for i in run_page_checks(Page("http://e.test/", parse_html(html)))
        if i.rule == "img-alt-missing"
    )
    assert issue.line == 4
    assert issue.context == '<img src="x.png">'


def test_every_rule_is_documented():
    for info in RULES.values():
        assert info.summary and info.category in {"links", "accessibility", "seo", "technical"}
