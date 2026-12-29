from sitepreflight.dom import accessible_name, parse_html


def test_unclosed_and_implicitly_closed_elements():
    doc = parse_html("<ul><li>one<li>two</ul><p>a<p>b<div>c</div>")
    assert [li.text() for li in doc.iter("li")] == ["one", "two"]
    assert [p.text() for p in doc.iter("p")] == ["a", "b c"]


def test_stray_end_tags_are_ignored():
    doc = parse_html("<div></span><p>text</p></div></div>")
    assert doc.find("p").text() == "text"


def test_text_skips_scripts_and_hidden():
    doc = parse_html('<p>a<script>x()</script><span aria-hidden="true">b</span>c</p>')
    p = doc.find("p")
    assert p.text() == "a b c"
    assert p.text(skip_hidden=True) == "a c"


def test_anchor_targets_include_ids_and_names():
    doc = parse_html('<h2 id="x"></h2><a name="y"></a>')
    assert doc.anchor_targets() == {"x", "y"}


def test_accessible_name_precedence():
    doc = parse_html(
        '<span id="l1">Label one</span>'
        '<button id="b" aria-labelledby="l1" aria-label="ignored">text</button>'
    )
    assert accessible_name(doc.find("button"), doc) == "Label one"


def test_entities_are_decoded():
    doc = parse_html("<title>Fish &amp; Chips</title>")
    assert doc.find("title").text() == "Fish & Chips"
