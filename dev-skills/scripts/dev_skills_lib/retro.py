"""Session folders for retrospective discovery and cutoff lookup."""

import os
from pathlib import Path
import subprocess


def checkout_roots(repo):
    """Return the main checkout first, then its linked worktrees."""
    worktrees = subprocess.check_output(
        ["git", "-C", str(repo), "worktree", "list", "--porcelain", "-z"],
        text=True, stderr=subprocess.PIPE)
    fields = worktrees.split("\0")
    roots = list(dict.fromkeys(Path(field[9:]).resolve()
                               for field in fields if field.startswith("worktree ")))
    if not roots or "bare" in fields:
        raise ValueError("--repo must name a non-bare Git checkout")
    return roots


def transcript_roots(claude_root=None, codex_root=None, antigravity_root=None):
    """Resolve each host's configured roots or its defaults."""
    # A root option replaces only the default roots of its own host.
    home = Path.home()
    if not claude_root:
        # T3 Code runs Claude Code with a config folder for each profile in
        # ~/.claude-t3. Read only its projects folder; a profile without one
        # is left out instead of reported.
        claude_root = [home / ".claude" / "projects",
                       *sorted(path for path in (home / ".claude-t3").glob("*/projects") if path.is_dir())]
        if os.environ.get("CLAUDE_CONFIG_DIR"):
            claude_root.append(Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser() / "projects")
    if not codex_root:
        codex_homes = [home / ".codex"]
        if os.environ.get("CODEX_HOME"):
            codex_homes.append(Path(os.environ["CODEX_HOME"]).expanduser())
        codex_root = [folder / "sessions" for folder in codex_homes]
        for folder in codex_homes:
            archive = folder / "archived_sessions"
            if archive.is_dir():
                codex_root.append(archive)
    if not antigravity_root:
        # Antigravity has a CLI folder and an app folder; a user often has one
        # of them. T3 Code runs Antigravity with a private profile for each
        # provider instance and keeps its sessions in antigravity-acp there.
        # A missing default folder is left out instead of reported.
        t3_antigravity_roots = sorted((home / ".t3" / "userdata" / "providers" / "antigravity").glob("*/antigravity-acp"))
        antigravity_root = [path for path in (home / ".gemini" / "antigravity-cli",
                                              home / ".gemini" / "antigravity", *t3_antigravity_roots)
                            if path.is_dir()]
    claude_root = list(dict.fromkeys(path.expanduser().resolve() for path in claude_root))
    codex_root = list(dict.fromkeys(path.expanduser().resolve() for path in codex_root))
    antigravity_root = list(dict.fromkeys(path.expanduser().resolve() for path in antigravity_root))
    return claude_root, codex_root, antigravity_root
