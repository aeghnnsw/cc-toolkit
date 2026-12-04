"""A git runner for the dev-skills scripts."""
from __future__ import annotations

import os
import subprocess


def run(cwd: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git in `cwd` for the working tree there, not for one that the environment names.

    Return the completed process; a git command that fails does not raise. A missing git raises OSError, and git that
    runs longer than 10 seconds raises subprocess.TimeoutExpired. The C locale keeps Git's messages in English, so that
    callers can match them.
    """
    env = {key: value for key, value in os.environ.items()
           if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")}
    env["LC_ALL"] = "C"
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, env=env, timeout=10,
                          check=False)
