# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [0.1.0]

First release.

### Added
- Crawler for live sites and for local directories of static files (served on
  a temporary port, with pretty-URL resolution).
- Sitemap and robots.txt support; same-origin crawling with page limit,
  exclusions and parallel requests.
- Link checks: broken internal and external links, broken resources, broken
  `#fragment` anchors, redirected internal links.
- Accessibility rules: image alt text, form labels, link and button names,
  page language (missing or invalid tag), zoom disabled by the viewport,
  heading order (including `role="heading"`), iframe titles, duplicate ids,
  positive tabindex. Names follow the main ARIA sources (`aria-labelledby`,
  `aria-label`, labels, alt text of images inside, `title`); content in
  `<noscript>` and inline-hidden elements is skipped, so analytics snippets
  are not reported.
- SEO and technical rules: title and meta description (missing, length,
  duplicate), h1, canonical, noindex (meta tag and `X-Robots-Tag` header),
  robots.txt, sitemap, viewport, mixed content.
- Text, JSON, Markdown and SARIF 2.1.0 reports with source line numbers. SARIF
  points at the HTML files when a local directory is checked. Configurable
  `--fail-on` exit status; configuration in TOML or `pyproject.toml`.
- GitHub Action (`action.yml`); its `args` input is split with shell quoting
  rules but never run through a shell.
