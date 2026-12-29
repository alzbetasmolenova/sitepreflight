import json

import pytest
from conftest import SITE, page

from sitepreflight.cli import main


def run_cli(capsys, *args):
    code = main(["-q", *args])
    out, err = capsys.readouterr()
    return code, out, err


def test_directory_scan_fails_on_errors(capsys):
    code, out, _ = run_cli(capsys, str(SITE), "--no-color")
    assert code == 1
    assert "(local directory)" in out
    assert "broken-link" in out and "/menu.html -> HTTP 404." in out
    assert "127.0.0.1" not in out  # local server address is hidden
    assert out.rstrip().splitlines()[-1].startswith("Summary: 12 errors")


def test_fail_on_never_and_ignore(capsys):
    assert run_cli(capsys, str(SITE), "--fail-on", "never")[0] == 0
    code, out, _ = run_cli(
        capsys,
        str(SITE),
        "--fail-on",
        "warning",
        "--ignore",
        "broken-link,broken-resource",
        "--ignore",
        "img-alt-missing",
    )
    assert code == 1
    assert "broken-link" not in out and "img-alt-missing" not in out


def test_clean_site_passes(capsys, server):
    server.html("/", page())
    code, out, _ = run_cli(capsys, server.url + "/", "--no-site-checks")
    assert code == 0
    assert "No issues found." in out


def test_json_output(capsys, tmp_path):
    out_file = tmp_path / "report.json"
    code, out, _ = run_cli(capsys, str(SITE), "--format", "json", "--output", str(out_file))
    assert code == 1 and out == ""
    data = json.loads(out_file.read_text())
    assert data["tool"] == "sitepreflight"
    assert data["summary"]["error"] == 12
    assert {"rule", "severity", "url", "message", "line", "context"} <= set(data["issues"][0])


def test_markdown_and_summary_file(capsys, tmp_path):
    summary = tmp_path / "summary.md"
    summary.write_text("existing\n")
    code, out, _ = run_cli(capsys, str(SITE), "--format", "markdown", "--summary", str(summary))
    assert code == 1
    assert out.startswith("## sitepreflight report")
    assert "| `broken-link` | 🔴 error | 2 |" in out
    assert summary.read_text().startswith("existing\n## sitepreflight report")


def test_config_file(capsys, tmp_path, monkeypatch):
    (tmp_path / "sitepreflight.toml").write_text(
        'fail_on = "never"\nignore = ["img-alt-missing"]\n[severity]\n"broken-link" = "notice"\n'
    )
    monkeypatch.chdir(tmp_path)
    code, out, _ = run_cli(capsys, str(SITE), "--no-color")
    assert code == 0
    assert "img-alt-missing" not in out
    assert "notice   broken-link" in out
    # The command line wins over the file.
    assert run_cli(capsys, str(SITE), "--fail-on", "error")[0] == 1


def test_pyproject_config(capsys, tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text('[tool.sitepreflight]\nfail_on = "never"\n')
    monkeypatch.chdir(tmp_path)
    assert run_cli(capsys, str(SITE))[0] == 0


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ('fail_on = "fatal"', "unknown severity"),
        ('ignore = ["no-such-rule"]', "unknown rule"),
        ("max_pages = true", "wrong type"),
        ("colour = 1", "unknown key"),
        ("not toml", "sitepreflight.toml"),
    ],
)
def test_invalid_config(capsys, tmp_path, monkeypatch, config, message):
    (tmp_path / "sitepreflight.toml").write_text(config)
    monkeypatch.chdir(tmp_path)
    code, _, err = run_cli(capsys, str(SITE))
    assert code == 2
    assert message in err


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["/no/such/dir"],
        ["ftp://example.com"],
        [str(SITE), "--ignore", "nope"],
        [str(SITE), "--max-pages", "0"],
    ],
)
def test_usage_errors(capsys, args):
    assert run_cli(capsys, *args)[0] == 2


def test_list_rules(capsys):
    code, out, _ = run_cli(capsys, "--list-rules")
    assert code == 0
    assert "accessibility:" in out and "img-alt-missing" in out


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "sitepreflight" in capsys.readouterr().out
