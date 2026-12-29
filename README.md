# sitepreflight

**Pre-launch checks for websites.** `sitepreflight` crawls a site, or a folder
of built static files, and reports:

* broken links, broken `#anchors`, missing images and stylesheets;
* common accessibility problems such as missing alt text, form labels and
  page language, unnamed links and buttons, and disabled zoom;
* technical SEO problems such as missing or duplicate titles and
  descriptions, broken canonicals, `noindex`, and a missing `robots.txt` or
  sitemap;
* mixed content on HTTPS pages.

It is a single command, runs in seconds, needs no browser and has **no
dependencies** besides Python 3.11+. It is designed to run in CI, before a
deploy.

```text
$ sitepreflight ./dist
sitepreflight 0.1.0: ./dist (local directory)
5 page(s) crawled, 15 unique link(s) found in 0.1s

/
  error    broken-link                  line 16    /menu.html -> HTTP 404.
                                                   <a href="/menu.html">
  warning  broken-anchor                line 18    /about#owners: no element with id or name 'owners'.
                                                   <a href="/about#owners">
  error    img-alt-missing              line 25    Image has no alt attribute.
                                                   <img src="/img/bread.svg">
/blog/
  error    html-lang-missing            line 2     The <html> element has no lang attribute.
  error    form-label-missing           line 11    <input> has no associated label.
  ...

Summary: 12 errors, 7 warnings, 3 notices
```

## Why

Broken links and missing alt text are easy to fix and easy to miss. Lighthouse
and axe check one page at a time in a real browser. Link checkers check links
and nothing else. `sitepreflight` covers the middle ground: one fast pass over
**every page** of a small or medium site, with output you can act on (file,
line, element). It is meant for small business sites, portfolios,
documentation and blogs, the kind of site that usually has no QA team.

What it does **not** do:

* It does not execute JavaScript. Content rendered on the client is not seen.
  Point it at the pre-rendered or statically built output where you can.
* It does not replace a full accessibility audit. The rules cover problems
  that static HTML analysis can detect reliably. Colour contrast, keyboard
  traps and screen-reader behaviour still need a browser-based tool (such as
  axe or Lighthouse) and manual testing.

## Installation

```bash
pip install sitepreflight         # once published to PyPI
```

Until then, install it from GitHub:

```bash
pip install "git+https://github.com/alzbetasmolenova/sitepreflight.git"
```

Or install it from a clone:

```bash
git clone https://github.com/alzbetasmolenova/sitepreflight.git
cd sitepreflight
pip install .
```

`pipx install …` works the same way and keeps the tool isolated.

## Quick start

Check a live site:

```bash
sitepreflight https://example.com
```

Check a static build before deploying it. The folder is served on a temporary
local port; pretty URLs like `/about` resolve to `about.html`, as on most
static hosts:

```bash
npm run build
sitepreflight ./dist
```

The exit code is `0` when no issue at or above `--fail-on` (default: `error`)
was found, `1` when there were such issues, and `2` for usage or
configuration errors.

## Usage

```text
sitepreflight [options] TARGET
```

| Option | Description |
| --- | --- |
| `-f, --format text\|json\|markdown\|sarif` | Output format (default `text`). `sarif` is for GitHub code scanning. |
| `-o, --output FILE` | Write the report to a file. |
| `--summary FILE` | Also append a Markdown summary, e.g. to `$GITHUB_STEP_SUMMARY`. |
| `--fail-on error\|warning\|notice\|never` | Lowest severity that makes the command fail. |
| `--ignore RULE` | Ignore a rule. Repeat the option or separate rules with commas. |
| `--exclude REGEX` | Do not crawl or check URLs matching a regular expression. |
| `--max-pages N` | Stop after N pages (default 200). |
| `--external` | Also check links and resources on other sites. |
| `--no-resources` | Do not check images, scripts and stylesheets. |
| `--ignore-robots` | Crawl pages that `robots.txt` disallows. |
| `--no-site-checks` | Skip robots.txt, sitemap and duplicate-content checks. |
| `--timeout SEC`, `--workers N` | Timeout per request (default 10 s) and number of parallel requests (default 8). |
| `--config FILE` | Use a configuration file (see below). |
| `--list-rules` | List every rule with its default severity. |
| `-q, --quiet`, `--no-color` | Hide progress messages; disable colours. `NO_COLOR` is respected. |

### Examples

```bash
# Fail on warnings too, and check outgoing links
sitepreflight https://example.com --fail-on warning --external

# Skip the blog archive and two length rules
sitepreflight https://example.com --exclude '/blog/page/' \
  --ignore meta-description-length,title-length

# Machine-readable output
sitepreflight ./public --format json --output report.json

# SARIF for GitHub code scanning; results point at the HTML files and lines
sitepreflight ./public --format sarif --output sitepreflight.sarif
```

### How the crawl works

* If the start URL redirects (for example `http://` → `https://` or
  `example.com` → `www.example.com`), the crawl continues on the site where it
  ends up.
* It starts from the given URL plus every URL in the site's sitemap (found
  through `robots.txt` or at `/sitemap.xml`), so it also finds pages that
  nothing links to.
* It follows links within the same origin (scheme, host and port) and
  respects `robots.txt` unless you pass `--ignore-robots`.
* Every linked URL (pages, PDFs, images, scripts, stylesheets, icons) is
  requested once. It uses `HEAD`, and every failure is confirmed with `GET`,
  because many servers mishandle `HEAD`.
* External links that answer `429 Too Many Requests` or `999` (used by
  LinkedIn against bots) are not reported, because those answers say nothing
  about whether the page exists.
* Pages that are byte-for-byte identical under several URLs are checked only
  once, for example `/about` and `/about.html`.
* Page rules skip content inside `<template>`, `<noscript>` and hidden
  elements (`hidden`, `aria-hidden="true"`, inline `display: none` or
  `visibility: hidden`). Links in hidden content are still checked for
  being broken.
* Local directories behave like a static host. Folders without
  `index.html` return 404. Sitemap and `robots.txt` URLs that point at the
  production domain are mapped to the local copy, so nothing is fetched from
  the network. Canonical URLs may point to the production domain. Reports
  show paths instead of the temporary local address.

## Rules

Run `sitepreflight --list-rules` for the current list. Each rule has a
default severity that you can change in the configuration.

| Category | Rules |
| --- | --- |
| Links | `broken-link`, `broken-resource`, `broken-anchor`, `broken-external-link`, `redirected-link` |
| Accessibility | `img-alt-missing`, `form-label-missing`, `link-name-missing`, `button-name-missing`, `html-lang-missing`, `html-lang-invalid`, `viewport-zoom-disabled`, `heading-order`, `iframe-title-missing`, `duplicate-id`, `tabindex-positive` |
| SEO | `title-missing`, `title-length`, `title-duplicate`, `meta-description-missing`, `meta-description-length`, `meta-description-duplicate`, `h1-missing`, `h1-multiple`, `canonical-invalid`, `noindex` (meta tag or `X-Robots-Tag` header), `robots-txt-missing`, `sitemap-missing` |
| Technical | `http-error`, `mixed-content`, `viewport-missing` |

The accessibility rules map to WCAG 2.2 success criteria: 1.1.1 Non-text
Content, 1.3.1 Info and Relationships, 2.4.2 Page Titled, 2.4.3 Focus Order,
2.4.4 Link Purpose, 1.4.4 Resize Text, 3.1.1 Language of Page and 4.1.2 Name,
Role, Value. Accessible names are computed in a simplified way that follows
the browser algorithm. It understands `aria-labelledby`, `aria-label`,
`<label>`, text content, `alt` text of images inside links, SVG `<title>`,
`title` and placeholders.

## Configuration

Settings can live in `sitepreflight.toml` (or `.sitepreflight.toml`) in the
current directory, in `pyproject.toml` under `[tool.sitepreflight]`, or in a
file passed with `--config`. Command-line options win over the file.

```toml
fail_on = "error"                 # error | warning | notice | never
ignore = ["meta-description-length"]
exclude = ["/admin/"]             # regular expressions
max_pages = 500
external = false
respect_robots = true
timeout = 10
workers = 8

[severity]                        # override the default severity of rules
"redirected-link" = "warning"
```

See [`examples/sitepreflight.toml`](examples/sitepreflight.toml).

## GitHub Actions

This repository is also a GitHub Action. The report appears as the job
summary, and the job fails according to `--fail-on`:

```yaml
- uses: alzbetasmolenova/sitepreflight@v0.1.0
  with:
    target: ./dist                  # or a URL, e.g. a preview deployment
    args: --fail-on error
```

A complete workflow is in
[`examples/github-pages-check.yml`](examples/github-pages-check.yml).

To see the findings as code scanning alerts on the HTML files instead, write
SARIF and upload it:

```yaml
- uses: alzbetasmolenova/sitepreflight@v0.1.0
  with:
    target: ./dist
    args: --format sarif --output sitepreflight.sarif
- uses: github/codeql-action/upload-sarif@v3
  if: always()   # upload even when sitepreflight found errors
  with:
    sarif_file: sitepreflight.sarif
```

Code scanning needs the `security-events: write` permission, and for private
repositories GitHub Advanced Security. In
other CI systems, run `pip install sitepreflight && sitepreflight ./dist`.

## Development

```bash
git clone https://github.com/alzbetasmolenova/sitepreflight.git
cd sitepreflight
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest            # unit and end-to-end tests (local HTTP servers, no internet needed)
ruff check . && ruff format --check . && mypy
```

The code is organised as follows:

* `src/sitepreflight/dom.py`: a small, forgiving HTML tree and
  accessible-name computation;
* `rules.py`: the page rules and the rule registry;
* `crawler.py`: crawling, link, anchor and site-wide checks;
* `fetch.py`: HTTP;
* `serve.py`: the local static server;
* `report.py`: text, JSON, Markdown and SARIF output;
* `config.py`, `cli.py` and `action.py` (entry point of the GitHub Action).

`tests/site/` is a small sample website with deliberate problems that the
end-to-end tests check against.

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

[MIT](LICENSE)
