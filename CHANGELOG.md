# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [0.1.0] - unreleased

First release.

### Added
- Crawler for live sites and for local directories of static files (served on
  a temporary port, with pretty-URL resolution).
- Sitemap and robots.txt support; same-origin crawling with page limit,
  exclusions and parallel requests.
- Link checks: broken internal and external links, broken resources, broken
  `#fragment` anchors, redirected internal links.
- Accessibility rules: image alt text, form labels, link and button names,
  page language, zoom disabled by the viewport, heading order, iframe titles,
  duplicate ids, positive tabindex.
- SEO and technical rules: title and meta description (missing, length,
  duplicate), h1, canonical, noindex, robots.txt, sitemap, viewport, mixed
  content.
- Text, JSON and Markdown reports with source line numbers; configurable
  `--fail-on` exit status; configuration in TOML or `pyproject.toml`.
- GitHub Action (`action.yml`).
