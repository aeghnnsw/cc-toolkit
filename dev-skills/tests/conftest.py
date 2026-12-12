"""Check process visibility before pytest starts the Dev Skills suite."""

import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS), str(TESTS.parent / "scripts")]
import sandbox_check  # noqa: E402
from run_suite import ps_block  # noqa: E402
del sys.path[:2]

PS_MODULES = {"test_cleanup_plan.py", "test_codex_critic.py", "test_limit_call.py", "test_live_worktrees.py"}


def needs_ps(arg):
    path = Path(arg.split("::", 1)[0]).resolve()
    return path in (TESTS, TESTS.parent) or (path.parent == TESTS and path.name in PS_MODULES)


def pytest_sessionstart(session):
    config = session.config
    if config.option.collectonly or not any(needs_ps(arg) for arg in config.args):
        return

    # pytest also runs unittest setUpModule in each worker.
    patch = pytest.MonkeyPatch()
    patch.setattr(sandbox_check, "pytest_checked_ps", True)
    config.add_cleanup(patch.undo)
    if hasattr(config, "workerinput"):
        return
    block = ps_block()
    if block is not None:
        pytest.exit(
            f"A sandbox blocks ps ({block}). Run from the repository root outside the sandbox:\n"
            "python3 dev-skills/scripts/run_suite.py -- uv run --no-project --python '>=3.11' "
            "--with pytest --with pytest-cov --with pytest-xdist python -m pytest "
            "-p no:cacheprovider -n auto dev-skills/tests",
            returncode=2,
        )
