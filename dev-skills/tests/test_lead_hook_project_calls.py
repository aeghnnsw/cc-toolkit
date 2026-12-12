"""Project checks of the t3-project-lead hook for T3 Code calls.

A recorded session aims no call at another project, and each issue that it files names its
source thread.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import unittest

from lead_brief_support import READ_ONLY
from t3_project_lead_hook_support import (ENVIRONMENT_ID, LEAD_THREAD, OTHER_PROJECT, OTHER_PROJECT_CALLS, TASK_LINK,
                                          HookCase, project_calls, tool_payload)

# A lead works only in its own project (#666). A call that names no project uses the project of the calling
# thread. The hook cannot learn the project ID of the lead, so a call that names a project blocks.
PROJECT_LINES = ["BLOCKED: t3-project-lead: A lead works only in its own project.",
                 "Leave out projectId, allProjects, and scratch: the call then uses this project. For work of "
                 "another project, report it to that project's lead with t3_thread_send, or have a worker file "
                 "an issue there. Do not list or offer that work."]
# A lead's issue names its source thread with a T3 thread link in its body. The hook cannot tell which thread
# the link names, because a Codex hook may lack T3CODE_THREAD_ID. It accepts a link whose two IDs each hold a
# UUID, as the IDs of T3 Code do, so that no placeholder or made-up ID passes.
ISSUE_LINES = ["BLOCKED: t3-project-lead: A lead's issue names its source thread.",
               "Give the issue body the T3 thread link of its source thread, the thread where the user asked for "
               "it, as t3_thread_read returns it: t3-thread://v2/<environmentId>/<threadId>. Quote the user's "
               "request, and mark each rule that the user did not ask for as a proposal."]
SOURCE_LINK = f"t3-thread://v2/{ENVIRONMENT_ID}/4c6f8a2e-1b3d-4f5a-8e7c-9d0b1a2c3e4f"
LINKED_BODIES = (SOURCE_LINK, TASK_LINK,
                 f'Source thread: {SOURCE_LINK}\n\nThe user asked: "Relay any answer."',
                 f"Source thread: {SOURCE_LINK}.", f"Source thread: {TASK_LINK}, where the user asked.",
                 f"Source: [lead thread]({SOURCE_LINK}).\nProposal of the lead: one job at most.",
                 f"Source: <{SOURCE_LINK}>", f"Facts.\n\n> Source ({SOURCE_LINK})", f"Source:{SOURCE_LINK}",
                 f"Source: `{SOURCE_LINK}`", f"Source:\n\n```\n{TASK_LINK}\n```", f"Source: **{SOURCE_LINK}**",
                 f"t3-thread://v2/<environmentId>/<threadId>, here {SOURCE_LINK}")
UNLINKED_BODIES = ("Facts.", "", "https://github.com/o/r/issues/1", f"x{SOURCE_LINK}", f"-{SOURCE_LINK}",
                   f"{SOURCE_LINK}/more", SOURCE_LINK.replace("v2", "v1"), SOURCE_LINK.upper(),
                   f"t3-thread://v2/{ENVIRONMENT_ID}", f"t3-thread://v2/{ENVIRONMENT_ID}/",
                   f"[lead thread](t3-thread://v2/{ENVIRONMENT_ID})", SOURCE_LINK.replace("-4f5a-", "-4f5a\n-"),
                   "t3-thread://v2/<environmentId>/<threadId>", "t3-thread://v2/{environmentId}/{threadId}",
                   "t3-thread://v2/environmentId/threadId", "t3-thread://v2/%3CenvironmentId%3E/%3CthreadId%3E",
                   "t3-thread://v2/&lt;environmentId&gt;/&lt;threadId&gt;", "t3-thread://v2/＜id＞/＜id＞",
                   "t3-thread://v2/env-1/thread-lead-1", f"t3-thread://v2/{ENVIRONMENT_ID}/thread-lead-1",
                   "t3-thread://v2/X/Y", "t3-thread://v2/.../...")
# For each tool, the calls of OTHER_PROJECT_CALLS aimed at the lead's own project, which name no project.
OWN_PROJECT_CALLS = {
    "delegate_task": ({"task": READ_ONLY, "isolation": "worktree"},
                      {"task": READ_ONLY, "isolation": "worktree", "target": {"model": "model-a"}}),
    "create_threads": ({"threads": [{"prompt": "Fix it."}, {"prompt": "Check it.",
                                                            "target": {"model": "model-a"}}]},),
    "t3_thread_launch": ({"title": "Fix", "message": "Fix it.",
                          "workspaceStrategy": {"type": "existing_worktree", "worktreePath": "/w/lead"}},
                         {"title": "Fix", "message": "Fix it.", "scratch": False}),
    "t3_thread_list": ({"includeSubagents": True}, {"includeSubagents": True, "allProjects": False}),
    "list_issues": ({"state": "open"},),
}
# A report to another project's lead and an issue in another project's tracker are allowed (#666).
ALLOWED_PROJECT_CALLS = {
    "t3_thread_send": ({"threadId": "thread:other-lead", "projectId": OTHER_PROJECT,
                        "message": "Report: a shared script fails. Link: https://github.com/o/r/issues/1"},),
    "t3_thread_search": ({"query": "lead", "projectId": OTHER_PROJECT},),
    "create_issue": ({"projectId": OTHER_PROJECT, "title": "A shared script fails",
                      "body": f"Facts. Source thread: {SOURCE_LINK}"},),
}


class ProjectScopeTests(HookCase):
    """A recorded session aims no call at another project (#666)."""

    def setUp(self):
        super().setUp()
        self.record()

    def check_project(self, calls, *, allowed, env=None):
        """Check each call of `calls`; a blocked call prints the project lines."""
        jobs = [(host, tool_payload(host, name, tool_input, self.main)) for host, name, tool_input in calls]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda job: self.run_hook(*job, env), jobs))
        for (host, payload), result in zip(jobs, results):
            with self.subTest(host=host, payload=payload):
                if allowed:
                    self.assert_passes(result)
                else:
                    self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                    self.assertEqual(result.stderr.splitlines(), PROJECT_LINES)

    def test_a_call_aimed_at_another_project_is_blocked(self):
        # The check reads no T3CODE_THREAD_ID, which a Codex hook may lack (#612, #645).
        for env in (None, {"T3CODE_THREAD_ID": LEAD_THREAD}):
            self.check_project(project_calls(OTHER_PROJECT_CALLS), allowed=False, env=env)

    def test_the_same_call_aimed_at_the_own_project_passes(self):
        for env in (None, {"T3CODE_THREAD_ID": LEAD_THREAD}):
            self.check_project(project_calls(OWN_PROJECT_CALLS), allowed=True, env=env)

    def test_a_report_or_an_issue_in_another_project_passes(self):
        self.check_project(project_calls(ALLOWED_PROJECT_CALLS), allowed=True)

    def test_a_call_that_the_hook_cannot_check_is_blocked(self):
        # The hook fails closed: it cannot tell the lead's own project ID from another one, and it blocks
        # an input that it cannot read.
        self.check_project(project_calls({
            "delegate_task": ("not a dict", None, {"task": "Fix it.", "target": OTHER_PROJECT},
                              {"task": "Fix it.", "target": None}, {"task": "Fix it.", "projectId": None}),
            "create_threads": ({}, {"threads": {"prompt": "Fix it."}}, {"threads": ["Fix it."]},
                               {"threads": [{"prompt": "Fix it.", "target": [OTHER_PROJECT]}]}),
            "t3_thread_launch": ({"title": "Fix", "scratch": "false"}, {"title": "Fix", "projectId": ""}),
            "t3_thread_list": (None, {"allProjects": None}, {"allProjects": "false"}, {"allProjects": 0}),
            "list_issues": ([], {"projectId": None}),
        }), allowed=False)


class IssueLinkTests(HookCase):
    """A recorded session files no issue whose body lacks the T3 link of its source thread."""

    def setUp(self):
        super().setUp()
        self.record()

    def check_issues(self, inputs, *, allowed, env=None):
        """Check each create_issue input in each Claude Code and Codex name; a blocked call prints the issue
        lines."""
        jobs = [(host, tool_payload(host, name, tool_input, self.main))
                for host, name, tool_input in project_calls({"create_issue": inputs})]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda job: self.run_hook(*job, env), jobs))
        for (host, payload), result in zip(jobs, results):
            with self.subTest(host=host, payload=payload):
                if allowed:
                    self.assert_passes(result)
                else:
                    self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                    self.assertEqual(result.stderr.splitlines(), ISSUE_LINES)

    def test_an_issue_with_a_thread_link_passes(self):
        # The check reads no T3CODE_THREAD_ID, so the link may name any thread, and the issue any project.
        inputs = [{"title": "Fix it", "body": body} for body in LINKED_BODIES]
        inputs.append({"projectId": OTHER_PROJECT, "title": "Fix it", "body": LINKED_BODIES[1], "labels": ["bug"]})
        for env in (None, {"T3CODE_THREAD_ID": LEAD_THREAD}):
            self.check_issues(inputs, allowed=True, env=env)

    def test_an_issue_without_a_thread_link_is_blocked(self):
        inputs = [{"title": "Fix it", "body": body} for body in UNLINKED_BODIES]
        inputs.append({"projectId": OTHER_PROJECT, "title": "Fix it", "body": "Facts."})
        for env in (None, {"T3CODE_THREAD_ID": LEAD_THREAD}):
            self.check_issues(inputs, allowed=False, env=env)

    def test_an_issue_that_the_hook_cannot_check_is_blocked(self):
        self.check_issues(("not a dict", None, [], {"title": "Fix it"}, {"title": "Fix it", "body": None},
                           {"title": "Fix it", "body": [SOURCE_LINK]}, {"title": SOURCE_LINK, "body": "Facts."}),
                          allowed=False)


if __name__ == "__main__":
    unittest.main()
