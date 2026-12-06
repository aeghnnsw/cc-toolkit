"""Checks for the sci-project-layout skill.

The paths tests set up a temporary project with the Set up script and the
package name `demoproj`. Each check runs Python in a child process from the
project root with src/ on the import path, as `uv run` would. Git reads only
a temporary global config. The Set up script tests run the script in
temporary folders.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SKILL = PLUGIN_ROOT / "skills" / "sci-project-layout"
TEMPLATES = SKILL / "templates"
SET_UP = SKILL / "scripts" / "set_up.py"
ADDED = [
    "added docs/agents/layout.md",
    "added docs/agents/layout-notes.md",
    "added docs/agents/experiment-README.md",
    "added src/demoproj/paths.py",
    "added hooks/README.md",
]
KEY = "042-docking-baseline"
VERSION = "processed/kinase-actives/v2"
STEP = f"""\
import sys
from demoproj import paths

inputs = [paths.DATA / "{VERSION}"] + [paths.RESULTS / a for a in sys.argv[1:] if "/" in a]
with paths.new_run("{KEY}", step="02_dock", label="vina-exh16", inputs=inputs) as run:
    (run.dir / "scores.csv").write_text("ligand,score\\n")
    run.info["tools"] = {{"vina": "1.2.5"}}
    run.info["status"] = "set by the step"
    if "--fail" in sys.argv:
        raise RuntimeError("docking failed")
    print(run.dir)
"""


class Project:
    """A temporary git project with the paths template, a step, and one data version."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.root = tmp / "proj"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "DEMOPROJ_"))}
        self.env.update(
            GIT_CONFIG_GLOBAL=str(tmp / "gitconfig"),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CEILING_DIRECTORIES=str(tmp),
            GIT_AUTHOR_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.com",
            GIT_COMMITTER_NAME="Test",
            GIT_COMMITTER_EMAIL="test@example.com",
        )
        (tmp / "gitconfig").write_text("")
        install(self.root)
        experiment = self.root / "experiments" / KEY
        experiment.mkdir(parents=True)
        (experiment / "config.yaml").write_text("exhaustiveness: 16\n")
        (experiment / "02_dock.py").write_text(STEP)
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "start")
        (self.root / "data" / VERSION).mkdir(parents=True)

    def git(self, *args: str, cwd: Path | None = None) -> str:
        out = subprocess.run(
            ["git", *args], cwd=cwd or self.root, env=self.env,
            capture_output=True, text=True, check=True,
        )
        return out.stdout.strip()

    def python(self, *args: str, cwd: Path | None = None, **env: str) -> subprocess.CompletedProcess:
        cwd = cwd or self.root
        return subprocess.run(
            [sys.executable, *args], cwd=cwd, capture_output=True, text=True,
            env={**self.env, "PYTHONPATH": str(cwd / "src"), **env},
        )

    def value(self, name: str, cwd: Path | None = None, **env: str) -> str:
        out = self.python("-c", f"from demoproj import paths; print(paths.{name})", cwd=cwd, **env)
        if out.returncode:
            raise AssertionError(out.stderr)
        return out.stdout.strip()

    def worktree(self) -> Path:
        path = self.root / "trees" / "test-1-wt"
        self.git("worktree", "add", "-q", str(path), "-b", "test-1-wt")
        return path

    def dock(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        return self.python(f"experiments/{KEY}/02_dock.py", *args, cwd=cwd)


def set_up(root: Path, package: str = "demoproj") -> subprocess.CompletedProcess:
    """Run the Set up script in root."""
    return subprocess.run([sys.executable, str(SET_UP), package, "--root", str(root)],
                          capture_output=True, text=True)


def install(root: Path) -> None:
    """Make the package root/src/demoproj/ and run the Set up script in root."""
    package = root / "src" / "demoproj"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    out = set_up(root)
    if out.returncode:
        raise AssertionError(out.stderr)


def git_init(root: Path) -> dict[str, str]:
    """Make root a git repository that reads no user or system config; return the environment for git in it."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "init", "-q"], cwd=root, env=env, check=True)
    return env


def skill_body() -> str:
    """Return SKILL.md without its frontmatter."""
    return (SKILL / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)[2]


def run_record(run_dir: Path) -> dict:
    return json.loads((run_dir / "run.json").read_text())


class PathsTemplateTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Project(Path(tmp.name).resolve())

    def test_store_is_the_main_checkout(self) -> None:
        root = self.project.root
        self.assertEqual(self.project.value("STORE"), str(root))
        self.assertEqual(self.project.value("DATA"), str(root / "data"))
        self.assertEqual(self.project.value("RESULTS"), str(root / "results"))
        self.assertEqual(self.project.value("REPO"), str(root))

    def test_worktree_uses_the_main_checkout_store(self) -> None:
        worktree = self.project.worktree()
        self.assertEqual(self.project.value("STORE", cwd=worktree), str(self.project.root))
        self.assertEqual(self.project.value("REPO", cwd=worktree), str(worktree))

    def test_layout_store_set_in_a_worktree_moves_the_store(self) -> None:
        worktree = self.project.worktree()
        store = self.project.tmp / "big-disk" / "store"
        self.project.git("config", "layout.store", str(store), cwd=worktree)
        self.assertEqual(self.project.value("STORE"), str(store))
        self.assertEqual(self.project.value("STORE", cwd=worktree), str(store))

    def test_global_layout_store_is_ignored(self) -> None:
        self.project.git("config", "--global", "layout.store", str(self.project.tmp / "other"))
        self.assertEqual(self.project.value("STORE"), str(self.project.root))

    def test_environment_variable_comes_first(self) -> None:
        self.project.git("config", "layout.store", str(self.project.tmp / "configured"))
        store = self.project.tmp / "node-store"
        self.assertEqual(self.project.value("STORE", DEMOPROJ_STORE=str(store)), str(store))

    def test_relative_store_path_is_refused(self) -> None:
        out = self.project.python("-c", "from demoproj import paths", DEMOPROJ_STORE="store")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("StoreError: DEMOPROJ_STORE must be an absolute path, not: store", out.stderr)
        self.project.git("config", "layout.store", "store")
        out = self.project.python("-c", "from demoproj import paths")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("StoreError: git config layout.store must be an absolute path, not: store", out.stderr)

    def test_outside_git_needs_the_environment_variable(self) -> None:
        copy = self.project.tmp / "copy"
        install(copy)
        out = self.project.python("-c", "from demoproj import paths", cwd=copy)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("StoreError", out.stderr)
        self.assertIn("Set DEMOPROJ_STORE", out.stderr)

    def test_new_run_records_the_run(self) -> None:
        out = self.project.dock("--exhaustiveness", "16")
        self.assertEqual(out.returncode, 0, out.stderr)
        run_dir = Path(out.stdout.strip())
        self.assertEqual(run_dir.parent, self.project.root / "results" / KEY)
        self.assertRegex(run_dir.name, r"^\d{8}-\d{6}_vina-exh16$")
        self.assertEqual((run_dir / "config.yaml").read_text(), "exhaustiveness: 16\n")
        self.assertTrue((run_dir / "scores.csv").is_file())
        record = run_record(run_dir)
        self.assertEqual(record["run_id"], run_dir.name)
        self.assertEqual(record["experiment"], KEY)
        self.assertEqual(record["step"], "02_dock")
        self.assertEqual(record["status"], "succeeded")
        self.assertEqual(record["argv"], [f"experiments/{KEY}/02_dock.py", "--exhaustiveness", "16"])
        self.assertEqual(
            record["git"],
            {"sha": self.project.git("rev-parse", "HEAD"), "branch": "main", "dirty": False},
        )
        self.assertEqual(record["inputs"], [f"data/{VERSION}"])
        self.assertEqual(record["tools"], {"vina": "1.2.5"})
        for field in ("started_at", "finished_at"):
            self.assertIsNotNone(datetime.fromisoformat(record[field]).utcoffset())

    def test_run_is_recorded_as_running_until_it_ends(self) -> None:
        code = (
            "import json\nfrom demoproj import paths\n"
            f"with paths.new_run('{KEY}', step='01_prepare') as run:\n"
            "    print(json.loads((run.dir / 'run.json').read_text())['status'])\n"
        )
        out = self.project.python("-c", code)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "running")

    def test_untracked_file_makes_the_run_dirty(self) -> None:
        (self.project.root / "notes.txt").write_text("draft\n")
        out = self.project.dock()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(run_record(Path(out.stdout.strip()))["git"]["dirty"])

    def test_untracked_file_is_dirty_when_git_status_hides_it(self) -> None:
        self.project.git("config", "status.showUntrackedFiles", "no")
        (self.project.root / "notes.txt").write_text("draft\n")
        out = self.project.dock()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(run_record(Path(out.stdout.strip()))["git"]["dirty"])

    def test_failed_git_status_leaves_dirty_unknown(self) -> None:
        (self.project.root / ".git" / "index").write_bytes(b"not an index")
        out = self.project.dock()
        self.assertEqual(out.returncode, 0, out.stderr)
        git = run_record(Path(out.stdout.strip()))["git"]
        self.assertEqual(git["sha"], self.project.git("rev-parse", "HEAD"))
        self.assertIsNone(git["dirty"])

    def test_failed_step_marks_the_run_failed(self) -> None:
        out = self.project.dock("--fail")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("RuntimeError: docking failed", out.stderr)
        (run_dir,) = (self.project.root / "results" / KEY).iterdir()
        record = run_record(run_dir)
        self.assertEqual(record["status"], "failed")
        self.assertIsNotNone(record["finished_at"])

    def test_same_second_and_label_gets_a_suffix(self) -> None:
        results = self.project.root / "results" / KEY
        now = time.time()
        for offset in range(4):
            stamp = datetime.fromtimestamp(now + offset).strftime("%Y%m%d-%H%M%S")
            (results / f"{stamp}_vina-exh16").mkdir(parents=True)
        out = self.project.dock()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(Path(out.stdout.strip()).name.endswith("_vina-exh16-2"))

    def test_run_inputs_record_a_chain_that_citation_can_read(self) -> None:
        first = Path(self.project.dock().stdout.strip())
        second = self.project.dock(f"{KEY}/{first.name}")
        self.assertEqual(second.returncode, 0, second.stderr)
        second_dir = Path(second.stdout.strip())
        third = self.project.dock(f"{KEY}/{second_dir.name}")
        self.assertEqual(third.returncode, 0, third.stderr)
        store = self.project.root
        entry = run_record(Path(third.stdout.strip()))["inputs"][1]
        self.assertEqual(entry, f"results/{KEY}/{second_dir.name}")
        seen = []
        while entry:
            record = run_record(store / entry)
            self.assertEqual(record["status"], "succeeded")
            self.assertTrue(record["git"]["sha"])
            self.assertFalse(record["git"]["dirty"])
            seen.append(record["run_id"])
            entry = next((i for i in record["inputs"] if i.startswith("results/")), None)
        self.assertEqual(seen, [second_dir.name, first.name])

    def test_inputs_take_only_version_and_run_folders(self) -> None:
        run_dir = Path(self.project.dock().stdout.strip())
        rejected = {
            "a file in a run": f"paths.RESULTS / '{KEY}/{run_dir.name}/scores.csv'",
            "an experiment's results": f"paths.RESULTS / '{KEY}'",
            "a dataset without a version": "paths.DATA / 'processed/kinase-actives'",
            "a missing version": "paths.DATA / 'processed/kinase-actives/v9'",
            "a tracked file": "paths.REPO / '.gitignore'",
            "a folder outside the store": "paths.REPO / 'experiments'",
        }
        for case, expression in rejected.items():
            with self.subTest(case):
                code = (
                    "from demoproj import paths\n"
                    f"with paths.new_run('{KEY}', step='03_score', inputs=[{expression}]):\n"
                    "    pass\n"
                )
                out = self.project.python("-c", code)
                self.assertNotEqual(out.returncode, 0)
                self.assertIn("ValueError", out.stderr)
                self.assertIn("pinned by the recorded commit", out.stderr)
        self.assertEqual([p.name for p in (self.project.root / "results" / KEY).iterdir()], [run_dir.name])

    def test_inputs_through_a_symlinked_store(self) -> None:
        disk = self.project.tmp / "disk"
        (disk / "data" / VERSION).mkdir(parents=True)
        link = self.project.tmp / "store-link"
        link.symlink_to(disk)
        self.project.git("config", "layout.store", str(link))
        out = self.project.dock()
        self.assertEqual(out.returncode, 0, out.stderr)
        run_dir = Path(out.stdout.strip())
        self.assertEqual(run_dir.parent, link / "results" / KEY)
        self.assertEqual(run_record(run_dir)["inputs"], [f"data/{VERSION}"])

    def test_unknown_experiment_is_refused(self) -> None:
        code = "from demoproj import paths\nwith paths.new_run('999-typo', step='01_x'):\n    pass\n"
        out = self.project.python("-c", code)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("ValueError: No experiment folder", out.stderr)
        self.assertFalse((self.project.root / "results" / "999-typo").exists())

    def test_missing_git_needs_the_environment_variable(self) -> None:
        no_git = self.project.tmp / "empty-path"
        no_git.mkdir()
        out = self.project.python("-c", "from demoproj import paths", PATH=str(no_git))
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("git is not installed. Set DEMOPROJ_STORE", out.stderr)
        store = self.project.tmp / "node-store"
        (store / "data" / VERSION).mkdir(parents=True)
        out = self.project.python(
            f"experiments/{KEY}/02_dock.py", PATH=str(no_git), DEMOPROJ_STORE=str(store)
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(run_record(Path(out.stdout.strip()))["git"], {"sha": None, "branch": None, "dirty": None})

    def test_run_without_git_has_no_commit(self) -> None:
        copy = self.project.tmp / "copy"
        shutil.copytree(self.project.root, copy, ignore=shutil.ignore_patterns(".git"))
        store = self.project.tmp / "node-store"
        (store / "data" / VERSION).mkdir(parents=True)
        out = self.project.python(f"experiments/{KEY}/02_dock.py", cwd=copy, DEMOPROJ_STORE=str(store))
        self.assertEqual(out.returncode, 0, out.stderr)
        record = run_record(Path(out.stdout.strip()))
        self.assertEqual(record["git"], {"sha": None, "branch": None, "dirty": None})


class SetUpScriptTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "proj"
        self.root.mkdir()

    def run_set_up(self, package: str = "demoproj") -> list[str]:
        out = set_up(self.root, package)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.splitlines()

    def test_copies_the_templates_with_the_package_name(self) -> None:
        self.assertEqual(self.run_set_up(), ADDED + ["added .gitignore"])
        for template, name in (("layout.md", "docs/agents/layout.md"), ("paths.py", "src/demoproj/paths.py"),
                               ("hooks-README.md", "hooks/README.md")):
            text = (TEMPLATES / template).read_text(encoding="utf-8")
            self.assertEqual((self.root / name).read_text(encoding="utf-8"),
                             text.replace("myproj", "demoproj").replace("MYPROJ", "DEMOPROJ"))
        self.assertIn("DEMOPROJ_STORE", (self.root / "src/demoproj/paths.py").read_text(encoding="utf-8"))
        self.assertEqual((self.root / ".gitignore").read_text(encoding="utf-8"),
                         (TEMPLATES / "gitignore").read_text(encoding="utf-8"))
        # The check of the last Set up step finds no template name in the untracked copies.
        env = git_init(self.root)
        grep = subprocess.run(["git", "grep", "--untracked", "-n", "-e", "myproj", "-e", "MYPROJ"],
                              cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual((grep.returncode, grep.stdout), (1, ""))

    def test_fresh_set_up_gives_hooks_a_tracked_readme_and_no_hook(self) -> None:
        self.assertIn("added hooks/README.md", self.run_set_up())
        hooks = self.root / "hooks"
        self.assertEqual(sorted(path.name for path in hooks.iterdir()), ["README.md"])
        readme = hooks / "README.md"
        self.assertEqual(readme.stat().st_mode & 0o111, 0)
        text = readme.read_text(encoding="utf-8")
        self.assertIn("src/demoproj/", text)
        self.assertNotIn("myproj", text.lower())
        env = git_init(self.root)
        ignored = subprocess.run(["git", "check-ignore", "-q", "hooks/README.md"], cwd=self.root, env=env)
        self.assertEqual(ignored.returncode, 1)

    def test_keeps_an_existing_hooks_folder(self) -> None:
        hooks = self.root / "hooks"
        hooks.mkdir()
        (hooks / "README.md").write_text("# Our hooks\n", encoding="utf-8")
        own = hooks / "check-own-rule.sh"
        own.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        own.chmod(0o755)
        def snapshot() -> dict[str, tuple[bytes, int]]:
            return {path.name: (path.read_bytes(), path.stat().st_mode) for path in hooks.iterdir()}

        before = snapshot()
        self.assertIn("skipped hooks/README.md: it exists", self.run_set_up())
        self.assertEqual(snapshot(), before)

    def test_never_overwrites_a_file(self) -> None:
        for name in ("docs/agents/layout.md", "src/demoproj/paths.py"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("mine\n", encoding="utf-8")
        self.assertEqual(self.run_set_up(), [
            "skipped docs/agents/layout.md: it exists",
            "added docs/agents/layout-notes.md",
            "added docs/agents/experiment-README.md",
            "skipped src/demoproj/paths.py: it exists",
            "added hooks/README.md",
            "added .gitignore",
        ])
        for name in ("docs/agents/layout.md", "src/demoproj/paths.py"):
            self.assertEqual((self.root / name).read_text(encoding="utf-8"), "mine\n")
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(self.run_set_up(), [
            "skipped docs/agents/layout.md: it exists",
            "skipped docs/agents/layout-notes.md: it exists",
            "skipped docs/agents/experiment-README.md: it exists",
            "skipped src/demoproj/paths.py: it exists",
            "skipped hooks/README.md: it exists",
            "skipped .gitignore: it has every template line",
        ])
        self.assertEqual({path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}, before)

    def test_adds_the_missing_template_lines_to_an_existing_gitignore(self) -> None:
        own = "# Store\n/data\n.venv\n/logs"
        (self.root / ".gitignore").write_text(own, encoding="utf-8")
        self.assertEqual(self.run_set_up()[-1], "updated .gitignore: added 12 lines")
        self.assertEqual((self.root / ".gitignore").read_text(encoding="utf-8"), own + "\n\n" + "\n".join([
            "/results",
            "# Work folders and logs", "/.scratch", "/trees", "/.claude/worktrees",
            "# Environments, secrets, and local settings", "/.venv", "/.env", "/.claude/settings.local.json",
            "__pycache__/", "*.egg-info/", ".ipynb_checkpoints/",
        ]) + "\n")

    def test_reports_each_target_that_it_cannot_write_and_writes_nothing_outside_the_root(self) -> None:
        (self.root / "src").mkdir()
        (self.root / "src" / "demoproj").write_text("not a folder\n", encoding="utf-8")
        outside = self.root.parent / "outside-gitignore"
        outside.write_text("/data\n", encoding="utf-8")
        (self.root / ".gitignore").symlink_to(outside)
        out = set_up(self.root)
        self.assertEqual(out.returncode, 1, out.stderr)
        self.assertEqual(out.stdout.splitlines(), ADDED[:3] + [
            "error src/demoproj/paths.py: File exists",
            "added hooks/README.md",
            "skipped .gitignore: it is a symbolic link",
        ])
        self.assertEqual(outside.read_text(encoding="utf-8"), "/data\n")

    def test_refuses_a_package_name_or_root_that_set_up_cannot_use(self) -> None:
        cases = {
            "my-proj": "not a Python package name", "class": "not a Python package name",
            "2proj": "not a Python package name", "pröj": "not a Python package name",
            "": "not a Python package name",
            # The last Set up step looks for myproj, so a name that holds it would fail that check.
            "myproject": "the package name contains the template name myproj",
            "MyProj": "the package name contains the template name myproj",
        }
        for package, message in cases.items():
            with self.subTest(package=package):
                out = set_up(self.root, package)
                self.assertEqual(out.returncode, 2)
                self.assertIn(f"error: {message}", out.stderr)
                self.assertEqual(list(self.root.iterdir()), [])
        out = set_up(self.root / "missing")
        self.assertEqual(out.returncode, 2)
        self.assertIn("error: the project root is not a folder", out.stderr)
        self.assertEqual(list(self.root.iterdir()), [])


class SkillTextTest(unittest.TestCase):
    def test_body_names_each_host_instruction_file(self) -> None:
        body = skill_body()
        layout = (TEMPLATES / "layout.md").read_text(encoding="utf-8")
        for name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
            self.assertIn(f"`{name}`", body)
            self.assertIn(name, layout)

    def test_each_mode_and_the_layout_give_hooks_their_tracked_folder(self) -> None:
        body = skill_body()
        sections = dict(re.findall(r"^## (\S+(?: \S+)*)\n(.*?)(?=^## |\Z)", body, re.M | re.S))
        for mode in ("Set up", "Adopt", "Place"):
            with self.subTest(mode=mode):
                self.assertIn("hooks/", sections[mode])
        tracked = (TEMPLATES / "layout.md").read_text(encoding="utf-8").split("not tracked:")[0]
        self.assertRegex(tracked, r"(?m)^├── hooks/ ")
        readme = (TEMPLATES / "hooks-README.md").read_text(encoding="utf-8")
        for field in ("Purpose:", "Event:", "Inputs:", "On failure:"):
            self.assertIn(f"- {field}", readme)

    def test_layout_notes_of_each_host_say_where_a_hook_is_connected(self) -> None:
        connections = (".claude/settings.json", ".claude/settings.local.json", ".codex/hooks.json",
                       ".codex/config.toml", "~/.codex/hooks.json", "hook.<name>.command", "hook.<name>.event")
        for host in ("skills", "codex-skills", "antigravity-skills"):
            notes = PLUGIN_ROOT / host / "sci-project-layout" / "templates" / "layout-notes.md"
            text = notes.read_text(encoding="utf-8")
            with self.subTest(host=host):
                self.assertRegex(text, r"(?m)^\| [^|\n]*hook[^|\n]* \| \[11\]\(#11-project-hooks\) \|$")
                section = re.search(r"(?ms)^## 11\. Project hooks\n(.*?)(?=^## |\Z)", text)
                self.assertIsNotNone(section)
                for name in connections:
                    self.assertIn(f"`{name}`", section[1])

    def test_templates_name_no_cc_toolkit_skill(self) -> None:
        # Set up copies the templates into projects that may not have these skills.
        repository = PLUGIN_ROOT.parent
        skills = {path.parent.name for path in repository.glob("*/*skills/*/SKILL.md")}
        self.assertIn("matt-automode", skills)
        for template in sorted(TEMPLATES.iterdir()):
            text = template.read_text(encoding="utf-8")
            with self.subTest(template=template.name):
                self.assertEqual([name for name in sorted(skills)
                                  if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text)], [])


if __name__ == "__main__":
    unittest.main()
