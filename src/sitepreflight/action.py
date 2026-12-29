"""Entry point of the GitHub Action (action.yml).

Reads the target and extra arguments from environment variables and splits
the arguments with shell rules (so quoting works) without invoking a shell.
"""

import os
import shlex
import sys

from .cli import main


def action_argv(env: "os._Environ[str] | dict[str, str]") -> list[str]:
    argv = [env.get("SITEPREFLIGHT_TARGET") or "."]
    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary:
        argv += ["--summary", summary]
    return argv + shlex.split(env.get("SITEPREFLIGHT_ARGS", ""))


if __name__ == "__main__":
    sys.exit(main(action_argv(os.environ)))
