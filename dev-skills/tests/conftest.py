"""Check process visibility before pytest starts the Dev Skills suite."""

import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS), str(TESTS.parent / "scripts")]
import sandbox_check  # noqa: E402
from run_suite import ps_block  # noqa: E402
del sys.path[:2]

PS_MODULES = {"test_cleanup_plan.py", "test_codex_critic.py", "test_job_watch.py", "test_limit_call.py",
              "test_live_worktrees.py"}


def pytest_sessionstart(session):
    config = session.config
    if config.option.collectonly:
        return
    if hasattr(config, "workerinput"):
        # The controller checks before scheduling tests. Workers also run unittest setUpModule.
        mark_checked(config)
        return

    # A filter can exclude every module that needs ps. Wait for the selected node IDs then.
    filters = ("keyword", "markexpr", "ignore", "ignore_glob", "deselect", "lf", "stepwise")
    if any(config.getoption(name, default=False) for name in filters):
        return
    if any(Path(arg).resolve() in (TESTS, TESTS.parent) for arg in config.args):
        check_ps(config)


def pytest_collection_finish(session):
    if not hasattr(session.config, "workerinput"):
        check_selection(session.config, (item.nodeid for item in session.items))


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_node_collection_finished(node, ids):
    check_selection(node.config, ids)


def check_selection(config, ids):
    if config.option.collectonly or sandbox_check.pytest_checked_ps:
        return
    for nodeid in ids:
        path = config.rootpath / nodeid.split("::", 1)[0]
        if path.name in PS_MODULES and path.resolve().parent == TESTS:
            check_ps(config)
            return


def mark_checked(config):
    patch = pytest.MonkeyPatch()
    patch.setattr(sandbox_check, "pytest_checked_ps", True)
    config.add_cleanup(patch.undo)


def check_ps(config):
    block = ps_block()
    if block is not None:
        pytest.exit(
            f"A sandbox blocks ps ({block}). Run from the repository root outside the sandbox:\n"
            "python3 dev-skills/scripts/run_suite.py -- uv run --no-project --python '>=3.11' "
            "--with pytest --with pytest-cov --with pytest-xdist python -m pytest "
            "-p no:cacheprovider -n auto dev-skills/tests",
            returncode=2,
        )
    mark_checked(config)
