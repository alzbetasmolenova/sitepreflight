# Contributing to sitepreflight

Thanks for your interest! Bug reports, false positives and false negatives
from real websites are especially valuable.

## Reporting a problem

Open an issue with:

* the command you ran and the `sitepreflight --version` output;
* the smallest HTML snippet that reproduces it, if possible;
* what you expected and what happened.

Please do not paste private URLs or personal data.

## Development setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check . && mypy
```

The tests use local HTTP servers only. They need no internet connection.

## Adding a rule

1. Register the rule in `src/sitepreflight/rules.py` with `register(RuleInfo(...))`.
   Choose a short kebab-case id, a default severity and a one-sentence
   summary. For accessibility rules, link the relevant WCAG "Understanding"
   page.
2. Implement it in a function decorated with `@page_check`. Use the
   cross-page logic in `crawler.py` only if the rule needs more than one page.
3. Add tests to `tests/test_rules.py`. Include markup that **must be
   flagged** and valid markup that **must not be** flagged.
4. Update the rule table in `README.md` and add an entry to `CHANGELOG.md`.

Rules should have a very low false-positive rate. When in doubt, use a lower
severity or do not report.

## Pull requests

* Keep each pull request focused on one change.
* Make sure CI passes: tests, ruff and mypy.
* Code must keep working on Python 3.11+ and must not add runtime
  dependencies.

## Releasing (maintainers)

One-time setup:

1. On PyPI, add a [trusted publisher](https://docs.pypi.org/trusted-publishers/adding-a-publisher/)
   for the project `sitepreflight`: owner `alzbetasmolenova`, repository
   `sitepreflight`, workflow `release.yml`, environment `pypi`. For the very
   first release, use "pending publisher" in your PyPI account settings,
   because the project does not exist on PyPI yet.
2. On GitHub, create the environment `pypi` (Settings → Environments). Adding
   yourself as a required reviewer is recommended.

For each release:

1. Update `__version__` in `src/sitepreflight/__init__.py` and add a
   `## [x.y.z]` section to `CHANGELOG.md`.
2. Commit, then tag and push: `git tag v0.1.0 && git push origin v0.1.0`.
3. The `Release` workflow checks that the tag matches the version, runs the
   tests, builds and checks the package, publishes it to PyPI and creates the
   GitHub release with the changelog section and the built files.
4. People can then use the Action as `alzbetasmolenova/sitepreflight@v0.1.0`.
