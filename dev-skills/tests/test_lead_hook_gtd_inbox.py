"""GTD inbox checks of the t3-project-lead hook: a recorded session can run the calls of a gtd-inbox capture."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shlex
import tempfile
import unittest

from t3_project_lead_hook_support import ENVIRONMENT_ID, HOSTS, TASK_LINK, HookCase, shell_payload, tool_payload

# Each agent capture of a lead names the lead thread in its Source line, with the waiting item number (#973): the
# duplicate check of gtd-inbox and the decision relay find a capture by that link.
LEAD_LINK = f"t3-thread://v2/{ENVIRONMENT_ID}/4c6f8a2e-1b3d-4f5a-8e7c-9d0b1a2c3e4f"
NOTES = f"Source: {LEAD_LINK}, item 3\nContext: {TASK_LINK} waits on the merge order."
BINDING = '{"project_id": "abcdefghijklmnopqrst", "owner_id": "11111111-1111-4111-8111-111111111111"}'
REQUEST = json.dumps({"request_id": "22222222-2222-4222-8222-222222222222", "operations": [{
    "op": "create", "id": "33333333-3333-4333-8333-333333333333",
    "data": {"kind": "inbox", "title": "Review the travel options", "notes": NOTES}}]}, indent=2)
CAPTURE_LINES = ["BLOCKED: t3-project-lead: A lead's agent capture names the lead thread.",
                 "Start the notes of each agent capture with \"Source: t3-thread://v2/<environmentId>/<threadId>, "
                 "item <number>\": the T3 thread link of this lead thread, as t3_thread_read returns it, and the "
                 "waiting item number. Put a worker's thread link in the Context line. Run prepare as gtd-cloud.md "
                 "shows: "
                 "--config <binding copy> prepare <request file> '<operations>'."]
# The hook reads a Source line as `read --source` of gtd_sql.py does: the line starts with "Source:" after white
# space, its words split at white space and at the marks around a link, and each word loses a trailing . , ; : ! ?
# One word must be a whole T3 thread link with a UUID in each ID. Only ASCII white space separates words: the
# PostgreSQL class [[:space:]] of read --source holds no other white space in some database locales.
LINKED_NOTES = (NOTES, f"Source: {LEAD_LINK}", f"Source: <{LEAD_LINK}>, item 3",
                f"Source: [lead thread]({LEAD_LINK}), item 3", f"Source: `{LEAD_LINK}`",
                f"Context: a decision\n  Source:{TASK_LINK}.", f"Source: https://github.com/o/r/pull/1 **{LEAD_LINK}**!",
                f"Source: the lead\nSource: {LEAD_LINK}\r\nContext: x", f"Source:\t{LEAD_LINK}\x0b, item 3\x0c")
# None leaves out the notes.
UNLINKED_NOTES = (None, "", 7, [NOTES], "Source: lead-1, item 3", f"Context: {LEAD_LINK}", f"source: {LEAD_LINK}",
                  f"- Source: {LEAD_LINK}", f"Source:\n{LEAD_LINK}", f"Source: x{LEAD_LINK}",
                  f"Source: {LEAD_LINK}/more", f"Source: {LEAD_LINK}#c", f"Source: {LEAD_LINK.replace('v2', 'v1')}",
                  f"Source: {LEAD_LINK}%", f"Source: {LEAD_LINK.replace(ENVIRONMENT_ID, ENVIRONMENT_ID + '%ZZ')}",
                  "Source: t3-thread://v2/<environmentId>/<threadId>, item 3",
                  "Source: t3-thread://v2/env-1/thread-lead-1", f"Source: t3-thread://v2/{ENVIRONMENT_ID}/thread-lead-1",
                  f"Source: {LEAD_LINK}\u00a0, item 3", f"Source:\u00a0{LEAD_LINK}", f"\u00a0Source: {LEAD_LINK}",
                  f"Source: \u001c{LEAD_LINK}", f"Source: {LEAD_LINK}\u2007", f"Source: {LEAD_LINK}\u3000item 3")
PREFIX = "uv run --no-project --python '>=3.11' python"


def capture(notes, kind="inbox", label="new:1"):
    """Return a create operation of a GTD item; notes None leaves out the notes."""
    data = {"kind": kind, "title": "Decide the merge order (#973)"}
    if notes is not None:
        data["notes"] = notes
    return {"op": "create", "id": label, "data": data}


def request(operations):
    """Return the text of a GTD request file with `operations`."""
    return json.dumps({"request_id": "22222222-2222-4222-8222-222222222222", "operations": operations})


def add_file_patch(path, text):
    """Return a Codex apply_patch input that adds one file."""
    body = "".join(f"+{line}\n" for line in text.splitlines())
    return {"command": f"*** Begin Patch\n*** Add File: {path}\n{body}*** End Patch\n"}


class GtdInboxTests(HookCase):
    """Issue #531: a recorded lead session can run the calls of a gtd-inbox capture."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.home = cls.temp / "gtd-home"
        cls.binding = cls.home / ".config" / "cc-toolkit" / "gtd.json"
        cls.binding.parent.mkdir(parents=True)
        cls.binding.write_text(BINDING, encoding="utf-8")
        (cls.binding.parent / "other.json").write_text("{}", encoding="utf-8")
        cls.copy = cls.make_copy(cls.temp / "plugins" / "productivity-skills" / "installed")
        cls.dev_copy = cls.make_copy(cls.dev / "productivity-skills")
        cls.script = cls.copy / "scripts" / "gtd_sql.py"
        # A folder with the renderer but not the contract is not a Productivity Skills copy.
        cls.partial = cls.temp / "partial"
        (cls.partial / "scripts").mkdir(parents=True)
        (cls.partial / "scripts" / "gtd_sql.py").write_text("", encoding="utf-8")
        cls.private = cls.temp / "private"
        cls.private.mkdir()
        (cls.private / "held.json").write_text(REQUEST, encoding="utf-8")
        (cls.private / "notes.json").write_text('{"a": 1}', encoding="utf-8")
        (cls.private / "link.json").symlink_to(cls.main / "notes.json")
        # A link to a folder outside Git: `<link>/../main/r.json` is outside Git
        # when the link is followed first, and in the main work tree after a
        # host tool removes `..` first, as Node.js does.
        (cls.private / "deep").mkdir()
        cls.link_dir = cls.temp / "link-dir"
        cls.link_dir.symlink_to(cls.private / "deep")

    @staticmethod
    def make_copy(root):
        for relative in ("scripts/gtd_sql.py", "references/gtd-cloud.md", "references/gtd-planning.md",
                         "skills/gtd-inbox/SKILL.md", "codex-skills/gtd-inbox/SKILL.md"):
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_text("x\n", encoding="utf-8")
        return root

    def setUp(self):
        super().setUp()
        self.record()

    def check_gtd(self, allowed, blocked):
        env = {"HOME": str(self.home)}
        for cases, expected in ((allowed, True), (blocked, False)):
            self.check([(host, tool_payload(host, name, tool_input, self.main))
                        for host, name, tool_input in cases], allowed=expected, env=env)

    def test_reads_of_the_installed_copy_and_the_binding_pass(self):
        cloud = self.copy / "references" / "gtd-cloud.md"
        skill = self.copy / "codex-skills" / "gtd-inbox" / "SKILL.md"
        allowed = (("claude", "Read", {"file_path": str(cloud)}),
                   ("claude", "Read", {"file_path": str(self.binding)}),
                   ("claude", "Grep", {"pattern": "binding", "path": str(self.copy / "references")}),
                   ("codex", "Bash", {"command": f"cat {skill}"}),
                   ("codex", "Bash", {"command": f"sed -n 1,80p {self.copy}/references/gtd-planning.md"}),
                   ("codex", "Bash", {"command": "cat ~/.config/cc-toolkit/gtd.json"}),
                   ("antigravity", "read_file", {"Path": str(self.copy / "skills" / "gtd-inbox" / "SKILL.md")}),
                   ("antigravity", "read_file", {"Path": str(cloud)}))
        blocked = (("claude", "Read", {"file_path": str(self.binding.parent / "other.json")}),
                   ("claude", "Read", {"file_path": str(self.dev_copy / "references" / "gtd-cloud.md")}),
                   ("claude", "Read", {"file_path": str(self.partial / "scripts" / "gtd_sql.py")}),
                   ("claude", "Read", {"file_path": f"{self.copy}/../../../notes.md"}),
                   ("codex", "Bash", {"command": f"cat {cloud} | head"}),
                   ("codex", "Bash", {"command": f"cp {self.binding} {self.private}/binding.json"}),
                   ("antigravity", "read_file", {"Path": str(self.main / "notes.md")}))
        self.check_gtd(allowed, blocked)

    def test_reads_of_gtd_files_outside_git_pass(self):
        """Issue #621: a lead could not read the binding copy and request files that it wrote."""
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        folder = Path(temp_dir.name).resolve() / "gtd-31"
        folder.mkdir()
        for name, text in (("binding.json", BINDING), ("request.json", REQUEST), ("other.json", '{"a": 1}'),
                           ("request.txt", REQUEST), ("broken.json", REQUEST[:-1])):
            (folder / name).write_text(text, encoding="utf-8")
        (folder / "link.json").symlink_to(self.main / "notes.json")
        inside = self.main / "r.json"
        inside.write_text(REQUEST, encoding="utf-8")
        self.addCleanup(inside.unlink)
        allowed = (("claude", "Read", {"file_path": str(folder / "binding.json")}),
                   ("claude", "Read", {"file_path": str(folder / "request.json")}),
                   ("codex", "Bash", {"command": f"cat {folder}/request.json"}),
                   ("antigravity", "read_file", {"Path": str(folder / "binding.json")}))
        blocked = [("claude", "Read", {"file_path": str(folder / name)})
                   for name in ("other.json", "request.txt", "broken.json", "link.json", "missing.json")]
        blocked += [("claude", "Read", {"file_path": str(inside)}), ("codex", "Bash", {"command": f"ls {folder}"}),
                    ("codex", "Bash", {"command": f"cat {folder}/request.json {self.main}/notes.md"})]
        self.check_gtd(allowed, blocked)

    def test_the_renderer_of_an_installed_copy_passes(self):
        prefix = "uv run --no-project --python '>=3.11' python"
        allowed = (("claude", "Bash", {"command": f"{prefix} {self.script} --config {self.private}/b.json read "
                                                  "--kind inbox --limit 50"}),
                   ("claude", "Bash", {"command": f"{prefix} {self.script} uuid --count 2"}),
                   ("codex", "Bash", {"command": f"{prefix} {self.script} uuid"}),
                   ("claude", "Bash", {"command": f"uv run -q --no-cache --no-project --python=3.13 python3 "
                                                  f"'{self.script}' apply {self.private}/held.json"}),
                   ("codex", "Bash", {"command": f"uv run --offline --quiet --no-project --python '>=3.11' "
                                                 f"python {self.script} get 33333333-3333-4333-8333-333333333333"}),
                   ("codex", "exec_command", {"cmd": f"bash -lc \"{prefix} {self.script} receipt x\""}),
                   ("antigravity", "run_command", {"CommandLine": f"{prefix} {self.script} read"}))
        blocked = (("claude", "Bash", {"command": f"uv run --with requests --no-project python {self.script} read"}),
                   ("claude", "Bash", {"command": f"uv run python {self.script} read"}),
                   ("claude", "Bash", {"command": f"uv run --python '>=3.11' python {self.script} read"}),
                   ("claude", "Bash", {"command": f"uv run --no-project --python /usr/bin/env python {self.script} "
                                                  "read"}),
                   ("codex", "Bash", {"command": f"uv run --no-project --python={self.script} python {self.script} "
                                                 "read"}),
                   ("claude", "Bash", {"command": f"{prefix} {self.dev_copy}/scripts/gtd_sql.py read"}),
                   ("claude", "Bash", {"command": f"{prefix} {self.partial}/scripts/gtd_sql.py read"}),
                   ("claude", "Bash", {"command": f"{prefix} {self.copy}/references/gtd_sql.py read"}),
                   ("claude", "Bash", {"command": f"{prefix} {self.copy}/scripts/other.py read"}),
                   ("claude", "Bash", {"command": f"{prefix} -c 'print(1)'"}),
                   ("claude", "Bash", {"command": f"{prefix} -I {self.script} read"}),
                   ("claude", "Bash", {"command": f"uv run --no-project --python '>=3.11' {self.script} read"}),
                   ("claude", "Bash", {"command": f"{prefix} {self.script} read | head"}),
                   ("claude", "Bash", {"command": f"{prefix} {self.script} read > {self.private}/out.json"}),
                   ("claude", "Bash", {"command": f"UV_CACHE_DIR=/tmp/x {prefix} {self.script} read"}),
                   ("codex", "Bash", {"command": "uv pip install requests"}),
                   ("claude", "Bash", {"command": "uuidgen"}),
                   ("codex", "Bash", {"command": "uv run --no-project --python"}),
                   ("antigravity", "run_command", {"CommandLine": f"{prefix} {self.script} read && ls"}))
        self.check_gtd(allowed, blocked)

    def test_a_whole_gtd_file_write_outside_git_passes(self):
        allowed = (("claude", "Write", {"file_path": str(self.private / "binding.json"), "content": BINDING}),
                   ("claude", "Write", {"file_path": str(self.private / "request.json"), "content": REQUEST}),
                   ("claude", "Write", {"file_path": str(self.private / "new" / "r.json"), "content": REQUEST}),
                   ("claude", "Write", {"file_path": str(self.private / "held.json"), "content": REQUEST}),
                   ("codex", "apply_patch", add_file_patch(self.private / "request-2.json", REQUEST)),
                   ("antigravity", "write_file", {"Path": str(self.private / "b.json"), "Content": BINDING,
                                                  "Overwrite": False}),
                   ("antigravity", "write_file", {"Path": str(self.private / "r.json"), "Content": REQUEST}))
        not_gtd = (BINDING[:-1] + ', "x": "y"}', '{"request_id": "x", "operations": {}}', '{"a": 1}',
                   "[1, 2]", "not json", "")
        blocked = ([("claude", "Write", {"file_path": str(self.private / "x.json"), "content": text})
                    for text in not_gtd]
                   + [("claude", "Write", {"file_path": str(self.private / "request.txt"), "content": REQUEST}),
                      ("claude", "Write", {"file_path": str(self.lead / "request.json"), "content": REQUEST}),
                      ("claude", "Write", {"file_path": str(self.dev / "binding.json"), "content": BINDING}),
                      ("claude", "Write", {"file_path": str(self.main / ".git" / "r.json"), "content": REQUEST}),
                      ("claude", "Write", {"file_path": str(self.private / "notes.json"), "content": REQUEST}),
                      ("claude", "Write", {"file_path": str(self.private / "link.json"), "content": REQUEST}),
                      ("claude", "Write", {"file_path": str(self.private), "content": REQUEST}),
                      ("claude", "Write", {"file_path": str(self.binding), "content": BINDING}),
                      ("claude", "Write", {"file_path": str(self.binding.parent / "GTD.json"), "content": BINDING}),
                      ("claude", "Write", {"file_path": str(self.binding.parent / "r.json"), "content": REQUEST}),
                      ("claude", "Write", {"file_path": f"{self.private}/../main/r.json", "content": REQUEST}),
                      ("claude", "Write", {"file_path": f"{self.link_dir}/../main/r.json", "content": REQUEST}),
                      ("claude", "Write", {"file_path": "request.json", "content": REQUEST}),
                      ("claude", "Write", {"file_path": "~/r.json", "content": REQUEST}),
                      ("claude", "Edit", {"file_path": str(self.private / "held.json"), "old_string": "a",
                                          "new_string": "b"}),
                      ("codex", "apply_patch", {"command": add_file_patch(self.private / "a.json", REQUEST)["command"]
                                                .replace("*** Add File", "*** Update File")}),
                      ("codex", "apply_patch", {"command": add_file_patch(self.private / "a.json", REQUEST)["command"]
                                                .replace("*** End Patch", "*** Delete File: notes.md\n*** End Patch")}),
                      ("codex", "apply_patch", add_file_patch(self.main / "r.json", REQUEST)),
                      ("codex", "apply_patch", add_file_patch("~/r.json", REQUEST)),
                      ("codex", "apply_patch", add_file_patch("r.json", REQUEST)),
                      ("codex", "apply_patch", add_file_patch(self.private / "x.json", '{"a": 1}')),
                      ("codex", "apply_patch", add_file_patch(self.private / "notes.json", REQUEST)),
                      ("antigravity", "write_file", {"Path": str(self.main / "r.json"), "Content": REQUEST}),
                      ("antigravity", "write_file", {"Path": str(self.private / "x.json"), "Content": "[]"}),
                      ("antigravity", "write_file", {"Path": str(self.private / "notes.json"), "Content": REQUEST}),
                      ("antigravity", "write_file", {"Path": str(self.private / "held.json"), "Content": REQUEST,
                                                     "Append": True}),
                      ("antigravity", "edit_file", {"Path": str(self.private / "held.json"), "Target": "a",
                                                    "Replacement": "b"})])
        self.check_gtd(allowed, blocked)
        self.assertEqual(sorted(path.name for path in self.private.iterdir()),
                         ["deep", "held.json", "link.json", "notes.json"])

    def test_a_failed_git_check_blocks_and_the_locale_does_not_matter(self):
        write = tool_payload("claude", "Write", {"file_path": str(self.private / "r.json"), "content": REQUEST},
                             self.main)
        read = tool_payload("claude", "Read", {"file_path": str(self.copy / "references" / "gtd-cloud.md")},
                            self.main)
        for payload in (write, read):
            with self.subTest(payload=payload):
                result = self.run_hook("claude", payload, {"HOME": str(self.home), "PATH": "/nonexistent"})
                self.assert_blocks("claude", result)
                self.assert_passes(self.run_hook("claude", payload, {"HOME": str(self.home),
                                                                     "LC_ALL": "de_DE.UTF-8"}))

    def prepare(self, operations, config=None):
        """Return a renderer prepare command; `operations` is a list to write as JSON, or the word as it is."""
        config = f"--config {self.private}/b.json" if config is None else config
        word = operations if isinstance(operations, str) else json.dumps(operations)
        return " ".join(part for part in (PREFIX, str(self.script), config, "prepare",
                                          f"{self.private}/r-new.json", shlex.quote(word)) if part)

    def writes(self, text):
        """Return a whole-file write of `text` to a new request file in each host's write tool."""
        return (("claude", "Write", {"file_path": str(self.private / "r-new.json"), "content": text}),
                ("codex", "apply_patch", add_file_patch(self.private / "r-new.json", text)),
                ("antigravity", "write_file", {"Path": str(self.private / "r-new.json"), "Content": text}))

    def check_captures(self, commands, writes, *, allowed):
        """Check prepare commands, in each host's shell form, and whole-file writes; a blocked call prints the
        capture lines."""
        jobs = [(HOSTS[index % len(HOSTS)], shell_payload(HOSTS[index % len(HOSTS)], command, self.main))
                for index, command in enumerate(commands)]
        jobs += [(host, tool_payload(host, name, tool_input, self.main)) for host, name, tool_input in writes]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda job: self.run_hook(*job, {"HOME": str(self.home)}), jobs))
        for (host, payload), result in zip(jobs, results):
            with self.subTest(host=host, payload=payload):
                if allowed:
                    self.assert_passes(result)
                else:
                    self.assertEqual(self.block_lines(host, result), CAPTURE_LINES)

    def test_a_capture_without_a_lead_thread_link_is_blocked(self):
        requests = [[capture(notes)] for notes in UNLINKED_NOTES]
        requests.append([capture(NOTES), capture("Source: lead-1, item 4", label="new:2")])
        requests.append([{"op": "delete_capture", "id": "33333333-3333-4333-8333-333333333333",
                          "expected_revision": 1}, capture(None)])
        commands = [self.prepare(operations) for operations in requests]
        commands.append(self.prepare([capture(None)], config=f"--config={self.private}/b.json"))
        commands.append(self.prepare([capture(None)], config=""))
        writes = [call for operations in requests for call in self.writes(request(operations))]
        self.check_captures(commands, writes, allowed=False)

    def test_a_capture_with_a_lead_thread_link_passes(self):
        requests = [[capture(notes)] for notes in LINKED_NOTES]
        requests.append([capture(NOTES), capture(LINKED_NOTES[3], label="new:2")])
        # Only an inbox create is a capture: other operations and kinds pass.
        requests.append([{"op": "delete_capture", "id": "33333333-3333-4333-8333-333333333333",
                          "expected_revision": 1}])
        requests.append([capture(None, kind="action"), capture("Goal: ship it.", kind="project", label="new:2"),
                         {"op": "patch", "id": "33333333-3333-4333-8333-333333333333", "expected_revision": 1,
                          "patch": {"notes": "Context: none"}}])
        commands = [self.prepare(operations) for operations in requests]
        commands += [self.prepare([capture(NOTES)], config=f"--config={self.private}/b.json"),
                     self.prepare([capture(NOTES)], config=""),
                     f"{PREFIX} {self.script} --config {self.private}/b.json read --kind inbox --source prepare",
                     f"{PREFIX} {self.script} --config {self.private}/b.json apply {self.private}/held.json"]
        writes = [call for operations in requests for call in self.writes(request(operations))]
        self.check_captures(commands, writes, allowed=True)

    def test_only_exact_prepare_help_passes_without_operations(self):
        renderer = f"{PREFIX} {self.script}"
        self.check_captures([f"{renderer} {config}prepare {flag}"
                             for flag in ("--help", "-h")
                             for config in ("", "--config b.json ", "--config=b.json ")], (), allowed=True)
        self.check_captures([f"{renderer} prepare {args}" for args in (
            "--hel", "-h extra", "--help --help", "r.json --help", "--help '[]'")], (), allowed=False)
        self.check_captures([f"{renderer} {config} prepare -h" for config in (
            "--config --help", "--config --config", "--config -h", "--config=", "--config ''")], (), allowed=False)

    def test_a_prepare_that_the_hook_cannot_read_is_blocked(self):
        linked = json.dumps([capture(NOTES)])
        commands = (self.prepare([capture(NOTES)], config=f"--conf {self.private}/b.json"),
                    self.prepare([capture(NOTES)], config=f"--config {self.private}/b.json --config b.json"),
                    self.prepare("not json"), self.prepare(json.dumps(capture(NOTES))), self.prepare("[1]"),
                    f"{PREFIX} {self.script} prepare {self.private}/r-new.json",
                    f"{PREFIX} {self.script} prepare {self.private}/r-new.json {shlex.quote(linked)} more",
                    f"{PREFIX} {self.script} -h prepare {self.private}/r-new.json {shlex.quote(linked)}")
        self.check_captures(commands, (), allowed=False)


if __name__ == "__main__":
    unittest.main()
