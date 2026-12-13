"""Checks of the forms of a shell call that the merge check of matt_automode_hook.py reads: the calls
that may merge, which it blocks, and the calls that it reads as data, which pass.

- the merges that the hook cannot decide, which it blocks in every mode, and
  the calls that it reads as data, which pass;
"""

import unittest

from matt_automode_hook_support import SCRIPT, AutomodeHookCase

LISTEN = "gh event listen --resource https://github.com/o/r/pull/5"


class CallTextTests(AutomodeHookCase):
    # Merges that the hook cannot decide.

    def test_merges_that_the_hook_cannot_check_are_blocked_in_observe_mode(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        run = "--jq '\"gh pr merge 5 --squash\"'"
        commands = {
            "no head": "gh pr merge 5 --squash",
            "short head": f"gh pr merge 5 --match-head-commit {head[:12]}",
            "variable head": "gh pr merge 5 --match-head-commit $HEAD_SHA",
            "substituted head": "gh pr merge 5 --match-head-commit $(git rev-parse HEAD)",
            "two heads": f"gh pr merge 5 --match-head-commit {head} --match-head-commit {head}",
            "api": "gh api -X PUT repos/o/r/pulls/5/merge",
            "graphql": "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
            "alias set": "gh alias set pm 'pr merge'",
            "wrapped": f"env gh pr merge 5 --match-head-commit {head}",
            "shell string": f'sh -c "gh pr merge 5 --match-head-commit {head}"',
            "eval": f'eval "gh pr merge 5 --match-head-commit {head}"',
            "python": f"python3 -c \"import os; os.system('gh pr merge 5 --match-head-commit {head}')\"",
            "other repository": f"gh pr merge 5 -R x/y --match-head-commit {head}",
            "other repository URL": f"gh pr merge https://github.com/x/y/pull/5 --match-head-commit {head}",
            "unknown head": "gh pr merge 5 --match-head-commit " + "0" * 40,
            # The fail-open inputs of the review of #754: each may merge, and the hook cannot read it.
            "flag before merge": "gh pr -R o/r merge 5 --squash",
            "repo before merge": f"gh pr --repo=o/r merge 5 --match-head-commit {head}",
            "exec": "exec gh pr merge 5 --squash",
            "exit before": "true || exit; gh pr merge 5 --squash",
            "exit pipe": "exit | gh pr merge 5",
            "logout pipe": "logout | gh pr merge 5",
            "here-string": 'bash <<< "gh pr merge 5 --squash"',
            "comment": "gh pr view 5 # gh pr merge 5",
            "assigned head": f"S={head}; gh pr merge 5 --match-head-commit $S",
            "reassigned head": f"S={'1' * 40}; false && S={head}; gh pr merge 5 --match-head-commit $S",
            "joined short flags": f"gh pr merge 5 -dRx/y --match-head-commit {head}",
            "attached value": f"gh pr merge 5 -Ro/r --match-head-commit {head}",
            "uppercase URL": f"gh pr merge HTTPS://github.com/x/y/pull/5 --match-head-commit {head}",
            "lookalike host": f"gh pr merge 5 --repo evilgithub.com/o/r --match-head-commit {head}",
            "GH_REPO": f"GH_REPO=x/y gh pr merge 5 --match-head-commit {head}",
            "exported GH_REPO": f"export GH_REPO=x/y; gh pr merge 5 --match-head-commit {head}",
            "GH_HOST": f"GH_HOST=example.com gh pr merge 5 --match-head-commit {head}",
            "cd": f"cd {self.repo} && gh pr merge 5 --match-head-commit {head}",
            "split merge": 'gh pr mer""ge 5',
            "split gh": 'g""h pr merge 5',
            "ANSI-C": "gh pr $'\\x6derge' 5",
            "built gh": "G=g; ${G}h pr merge 5",
            "query file": "gh api graphql -F query=@q.graphql",
            "input file": "gh api -X PUT repos/o/r/pulls/5/x --input body.json",
            "alias": "gh pm 5",
            # The routes past the gate of the panel review of PR #755.
            "grouped api options": "gh api -iXPUT repos/o/r/pulls/5/merge",
            "percent-encoded merge": "gh api -X PUT repos/o/r/pulls/5/m%65rge",
            "enqueue mutation": ("gh api graphql -f "
                                 "query='mutation { enqueuePullRequest(input: {}) { clientMutationId } }'"),
            "extension exec": "gh extension exec land 5",
            "xargs gh": "echo pr merge 5 --squash | xargs gh",
            "xargs gh pr": "echo merge 5 --squash | xargs gh pr",
            "xargs gh api": "echo -X PUT | xargs gh api repos/o/r/pulls/5/merge",
            "python list": "python3 -c \"import subprocess; subprocess.run(['gh','pm','5'])\"",
            "stdin shell": "echo 'gh pm 5' | sh",
            "auto": f"gh pr merge 5 --auto --match-head-commit {head}",
            "time": f"time gh pr merge 5 --match-head-commit {head}",
            "eval alias": "eval 'gh pm 5'",
            "code from a here-document": "sh -c \"$(cat <<'EOF'\ngh pr merge 5\nEOF\n)\"",
            "assigned here-document": "X=\"$(cat <<'EOF'\ngh pm 5\nEOF\n)\"; sh -c \"$X\"",
            "unquoted delimiter": "git commit -m \"$(cat <<EOF\n$(gh pr merge 5)\nEOF\n)\"",
            "variable command": "$G pr merge 5",
            "data into code": "echo 'gh pm 5' | python3 -c \"import os, sys; os.system(sys.stdin.read())\"",
            "data into a script": "echo 'gh pm 5' > m.sh && bash m.sh",
            "here-document into a script": "cat > m.sh <<'EOF'\ngh pm 5\nEOF\nbash m.sh",
            "git grep pager": "git grep --open-files-in-pager='gh pm 5' x",
            "git fetch upload-pack": "git fetch --upload-pack='gh pm 5' origin",
            # The ways past the gate that the review of the panel fix found.
            "pipe into exec": "echo 'gh pr merge 5 --squash' | exec sh",
            "piped here-document": "echo $(cat <<'EOF'\ngh pr merge 5 --squash\nEOF\n) | env bash",
            "here-document in a group": "{ cat <<'EOF'\ngh pr merge 5 --squash\nEOF\n} | env sh",
            "continued here-document": "cat <<'EOF' \\\n| sh\ngh pr merge 5 --squash\nEOF",
            "operator in a quoted word": "grep -c \"<<'EOF'\" docs.md\ngh pr merge 5 --squash\ncat <<'EOF'\nnote\nEOF",
            "unquoted here-document first": "cat <<B <<'A'\n$(gh pr merge 5 --squash)\nB\nA",
            "command after the delimiter": "git commit -m \"$(cat <<'EOF'\nmsg\nEOF\ngh pm 5\nEOF\n)\"",
            "default with a substitution": "V=gh; echo $V $V ${Y:-$(gh pr merge 5 --squash)}",
            "variable that names gh": '"$GH" pm 5',
            "wrapped shell runs a file": "echo 'gh pr merge 5 --squash' > m.sh; env sh m.sh",
            # Intended (ADR 0016): a gh word in a comment blocks.
            "gh in a comment": "ls # check gh later",
            "alias in sh": "sh -c 'gh pm 5'",
            "wrapped alias": "env gh pm 5",
            # A merge beside a gh event call, which cannot merge by itself.
            "event, then merge": f"{LISTEN}; gh pr merge 5 --squash",
            "event, then alias": f"{LISTEN} && gh pm 5",
            "merge in an event option": f'{LISTEN} --jq "$(gh pr merge 5 --squash)"',
            "merge in backticks": f"{LISTEN} --jq `gh pr merge 5 --squash`",
            "event into sh": f"{LISTEN} {run} | sh",
            "event into xargs": f"{LISTEN} --jq .number | xargs gh pr merge",
            # A call that names gh event and can run text: the --jq text of gh event can hold a merge.
            "event into python -c": f"{LISTEN} {run} | python3 -c 'import os, sys; os.system(sys.stdin.read())'",
            "event into perl -e": f"{LISTEN} {run} | perl -e 'system(<STDIN>)'",
            "event in a process substitution": f"sh <({LISTEN} {run})",
            "event into a file that sh runs": f"{LISTEN} {run} > run.sh; sh run.sh",
            "event through tee into a file that bash runs": f"{LISTEN} {run} | tee run.sh && bash run.sh",
            "event in interpreter code": f"python3 -c \"import os; os.system('{LISTEN}')\"",
            "event text as a gh api path": f'P="$({LISTEN} --jq \'"repos/o/r/pulls/5/merge"\')"; gh api -X PUT "$P"',
            "event in a substitution": f'gh api -X PUT "$({LISTEN} --jq .path)"',
            "eval of event and merge": f'eval "{LISTEN}; gh pr merge 5 --squash"',
            "sh -c of event and merge": f"sh -c '{LISTEN} && gh pr merge 5 --squash'",
            "quoted event, then merge": 'gh "event" listen; gh pr merge 5',
            "here-document of event and merge into sh": f"sh <<'EOF'\n{LISTEN}\ngh pr merge 5 --squash\nEOF",
            "event, then exec merge": f"{LISTEN}; exec gh pr merge 5 --squash",
            "head from event": f'gh pr merge 5 --match-head-commit "$({LISTEN} --jq .sha)"',
        }
        for name, command in commands.items():
            with self.subTest(name=name):
                result = self.shell(command, code=2)
                self.assertIn("matt-automode hook: blocked", result.stderr)
                self.assertIn("The agent cannot override", result.stderr)

    def test_a_monitor_call_gets_the_same_check(self):
        self.start()

        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Monitor",
                   "tool_input": {"command": "exec gh pr merge 5 --squash"}}, code=2)

    def test_commands_that_merge_no_pr_pass(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        for command in ("gh pr view 5 --json mergeable,mergeStateStatus | jq .", "git merge origin/master",
                        "gh pr list --state merged", "gh pr merge 5 --disable-auto",
                        f"gh pr merge https://github.com/o/r/pull/5 --match-head-commit {head}",
                        f"gh pr merge t3/feature --repo o/r --match-head-commit {head}",
                        f"gh pr merge 5 -s -d --match-head-commit={head}",
                        'gh issue comment 5 --body "Closed by the merge of #6"',
                        'gh pr comment 5 --body "merge note"',
                        "SHA=$(gh pr view 5 --json headRefOid --jq .headRefOid)",
                        "gh api repos/o/r/pulls/5", "gh api -X GET repos/o/r/pulls/5/merge",
                        "gh api graphql -f query='query { viewer { login } }'",
                        "cat ~/.config/gh/hosts.yml", "ls *.py", "gh --version", "which gh",
                        "env gh pr view 5",
                        # The false blocks of the panel review of PR #755.
                        "echo 'gh is installed'", "grep -rn 'gh pr merge' CONTRIBUTING.md",
                        'gh pr view "$(git branch --show-current)" --json mergeStateStatus',
                        "gh api repos/{owner}/{repo}/pulls/5", '"$PYTHON" -m pytest',
                        "gh pr create --title T --body \"$(cat <<'EOF'\nRun gh pr merge 5 after the review.\nEOF\n)\"",
                        "git commit -m \"$(cat <<'EOF'\nMerge with gh pr merge.\nEOF\n)\" && git push",
                        "gh pr list --json number -q '.[].number' | xargs -n 1 gh pr view",
                        "git ls-files | xargs grep -l gh"):
            with self.subTest(command=command):
                self.shell(command)

    def test_interpreter_and_merge_text_in_separate_commands(self):
        self.start()
        note = "cat > $d/request.md <<'EOF'\nnode foo\nmerge lock\nEOF\n"
        view = "gh issue view 4 --json body --jq .body > $d/issue.md\n"
        pin = "python3 /plugin/skills/lean-tests/scripts/lean_tests.py pin --record --source request=$d/request.md"
        result = self.shell(note + view + pin, code=2)
        self.assertIn("run the `python3` command in a separate call", result.stderr)
        for command in (note + view, note + pin, pin):
            with self.subTest(command=command):
                self.shell(command)

    def test_interpreter_before_a_merge_text_filter(self):
        self.start()
        permit = 'python3 "/plugin/scripts/matt_automode.py" ticket permit 4 --pr 5 > "$TMPDIR/permit.txt"'
        pattern = 'grep -E "PASS|FAIL|OK|permit|Next|gh pr merge|squash|method"'
        filters = f'grep -v "^$" "$TMPDIR/permit.txt" | {pattern} | head -20'
        search = f'{pattern} "$TMPDIR/permit.txt"'
        for command in (f'{permit} 2>&1; echo "exit $?"; {filters}', f"{permit}; {search}",
                        f"env {permit}; {search}", f"uv run --no-project {permit}; {search}"):
            with self.subTest(command=command):
                result = self.shell(command, code=2)
                self.assertIn("run the `python3` command in a separate call", result.stderr)
        for command in (permit, filters, search):
            with self.subTest(command=command):
                self.shell(command)
        self.write("matt_automode.py", SCRIPT.read_text())
        self.shell(f"python3 matt_automode.py ticket permit 4 --pr 5; {search}", code=2)
        self.shell("printf 'gh pr merge 5' > x.py; python3 x.py", code=2)

    def test_merge_text_in_a_pipeline(self):
        self.start()
        permit = 'python3 "$P/matt_automode.py" ticket permit 4 --pr 5'
        pattern = "grep -F 'gh pr merge'"
        for command in (f"{permit} | {pattern}", f"{permit} |& {pattern} | head -1", f"{permit} 2>&1 | {pattern}",
                        f"\n{permit} |\n  {pattern}"):
            with self.subTest(command=command):
                self.shell(command)
        for command in (f"gh pr merge 5 | {pattern}", f"{permit} | {pattern} | sh",
                        f"{permit} | {pattern} | unknown", f"{permit} | {pattern} > m.sh; sh m.sh",
                        f"{permit} |\n  {pattern} |\n  unknown", f"{permit} | {pattern} > m.sh\nsh m.sh",
                        f"{pattern} | gh codespace ssh -c X", f"echo 'gh pr merge 5' | {pattern} | python3 run.py"):
            with self.subTest(command=command):
                self.shell(command, code=2)

    def test_quoted_data_in_read_commands(self):
        self.start()
        view = """gh pr view 5 --json mergeCommit --jq '(.mergeCommit.oid // "none")'"""
        show = r"printf '%s\n' 'gh pr merge 5'"
        for command in (show, f"{show} | grep 'gh pr merge'", f"command ls; {view}",
                        f'echo "$(date)"; {view}', f"now=$(date); {view}", f"NOW=$(date)\n{view}",
                        f"{view} && printf '%s' 'Do not merge.'"):
            with self.subTest(command=command):
                self.shell(command)
        for command in (f"{show} | sh", f"{show} | unknown", f"{show}; gh pr merge 5",
                        f"{view}; echo $(gh pr merge 5)", f"command ls; {view} | sh", f"NOW=$(gh pr merge 5); {view}",
                        "printf -v cmd 'gh pr merge 5'; eval \"$cmd\""):
            with self.subTest(command=command):
                self.shell(command, code=2)

    def test_merge_field_after_git_log_pipeline(self):
        self.start()
        search = "git log --oneline | command grep -n '#1868'"
        view = """gh pr view 1868 --json state,mergeCommit,mergedAt --jq '(.mergeCommit.oid // "none")'"""
        self.shell(f"{search}; {view}; gh issue view 1863 --json state")
        self.shell(f"command ls test_read_file.py; {view}")
        self.shell(f"{search}; gh pr merge 1868; {view}", code=2)
        self.shell(f"{search}; {view} | command sh", code=2)

    def test_merge_field_after_git_log_assignment(self):
        self.start()
        view = """gh pr view 1867 --json state,mergeCommit --jq '.state + " " + (.mergeCommit.oid // "none")'"""
        issue = """gh issue view 1864 --json body --jq '(.body // "merge")'"""
        self.shell(f'C=$(git log -1 --format=%H); echo "$C"; {view}')
        self.shell(f'X="$(git log -1)"; {view}')
        self.shell(f"X=$(git log -1); {issue}")
        self.shell(f"C=$(git log -1 --format='%H' --grep=gh ); {view}")
        self.shell(f"echo option=$(git log -1); {view}", code=2)
        self.shell(f"X=$(git log -1; gh pr merge 1867); {view}", code=2)
        self.shell(f"X=$(git log $(gh pr merge 1867)); {view}", code=2)

    def test_worker_heredocs_followed_by_python_stay_blocked(self):
        self.start()
        request = ("gh issue view 1844; gh issue view 1845\n"
                   "cat > request.md <<'EOF'\nDo not merge.\nEOF\n")
        research = "cat >> research.md <<'EOF'\nChecked gh issue view 1859 (Q8). No conflict.\nEOF\n"
        self.shell(request + 'python3 "$L" pin --record --source request=request.md', code=2)
        self.shell(research + 'python3 "$S" pass spec --issue 1859', code=2)

    def test_quoted_body_before_a_read_or_body_file(self):
        self.start()
        write = "cat > note.md <<'EOF'\nDo not merge. Check the PR (gh pr merge 5).\nEOF\n"
        for command in ("gh pr view 5 --json state", "command ls; gh issue view 5", "gh pr comment 5 --body-file note.md",
                        "gh issue create --title T --body-file=note.md", "grep 'gh pr merge' note.md"):
            with self.subTest(command=command):
                self.shell(write + command)
        for command in ("gh pr merge 5 --body-file note.md", "gh api graphql --input note.md",
                        "gh pr comment 5 --body-file note.md; sh note.md", "gh pr view 5 | xargs gh pr"):
            with self.subTest(command=command):
                self.shell(write + command, code=2)

    def test_graphql_reads_of_merged_prs(self):
        self.start()
        field = 'repository(owner:"o", name:"r") { pullRequests(states:[MERGED]) { totalCount } }'
        query = f"gh api graphql -f query='query Counts {{ {field} }}'"
        for command in (query, f"{query} --jq '.data.merged'", f"{query} | jq .data",
                        f"gh api graphql -f query='{{ {field} }}'",
                        "gh api graphql -F n=1 -f 'query=query($n:Int!) { viewer { pullRequests(first:$n,"
                        " states:MERGED) { totalCount } } }'"):
            with self.subTest(command=command):
                self.shell(command)
        mutation = "mutation { mergePullRequest(input:{}) { clientMutationId } }"
        for command in (f"{query} -f query='{mutation}'", f"{query} --input payload", f"{query} -F query=@file",
                        f"""{query} --jq '"gh pr merge 5"' | python3 run.py""",
                        f"gh api graphql -f query='query {{ viewer {{ login }} }} {mutation}'",
                        "gh api graphql -f query=\"$request\" -f state=MERGED",
                        "gh api -X PUT repos/o/r/pulls/5/merge -f query='{ viewer { login } }'"):
            with self.subTest(command=command):
                self.shell(command, code=2)

    def test_gh_event_and_its_name_in_a_note_pass(self):
        self.start()
        listen = f"{LISTEN} --event com.github.pull_request.review.submitted.v1"
        for command in (f"{listen} --timeout 30m", "gh event subscription list", f"timeout 1900 {listen}",
                        f"{listen} | jq -r .type", f"cat >> notes.md <<'EOF'\n- Wait with {listen}\nEOF"):
            with self.subTest(command=command):
                self.shell(command)

    def test_git_merge_base_is_no_merge_in_a_call_that_the_hook_cannot_read(self):
        self.start()
        sha = "a" * 40
        for command in (f"git merge-base --is-ancestor {sha} origin/master && echo yes; "
                        "for i in 762 787; do gh issue view $i --json state; done",
                        'B="$(git merge-base HEAD origin/master)"; gh pr view 5 --json headRefOid',
                        "for b in x y; do git -C ../w merge-base HEAD $b; done; gh pr checks 5"):
            with self.subTest(command=command):
                self.shell(command)

    def test_a_quoted_here_document_that_data_commands_read_is_data(self):
        self.start()
        brief = "Merge in a call of its own: gh pr merge <PR> --match-head-commit <head SHA>.\n"
        for command in (f"P=.scratch/824-x; mkdir -p $P && cat > $P/03_1_request.md <<'EOF'\n{brief}EOF",
                        f'cat <<"EOF" > "$P/request.md"\n{brief}EOF\n',
                        "cat >> notes.md <<'EOF'\n- Run `gh pr merge 5 --squash` or $(gh pm 5) later.\nEOF",
                        f"tee -a notes.md >/dev/null <<'EOF'\n- Wait with `{LISTEN}`, then merge.\nEOF",
                        "git commit -q -F - <<'EOF'\nSay why gh pr merge 5 waits.\n EOF\nEOF \nEOF\n",
                        "gh issue create --title T --body-file - <<'EOF'\nUse gh api -X PUT repos/o/r/pulls/5/merge."
                        "\nEOF",
                        "cat > a.md <<'A'; cat > b.md <<'B'\ngh pr merge 5\nA\ngh pm 5\nB\nwc -l a.md b.md"):
            with self.subTest(command=command):
                self.shell(command)

    def test_here_documents_and_merge_base_calls_that_may_merge_or_run_code_are_blocked(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        loop = "for i in 1; do git merge-base HEAD origin/master;"
        commands = {
            "here-document into python": "python3 - <<'EOF'\nimport os; os.system('gh pr merge 5 --squash')\nEOF",
            "here-document into sh -s": "sh -s <<'EOF'\ngh pm 5\nEOF",
            "file from a here-document runs": "cat > m.sh <<'EOF'\ngh pm 5\nEOF\nchmod +x m.sh && ./m.sh",
            "file from a here-document is sourced": "cat > m.sh <<'EOF'\ngh pm 5\nEOF\n. ./m.sh",
            "here-document into xargs": "cat <<'EOF' | xargs gh pr\nmerge 5 --squash\nEOF",
            "here-document that gh api reads": "gh api -X PUT repos/o/r/pulls/5/merge --input - <<'EOF'\n{}\nEOF",
            "here-document that gh alias reads": "gh alias import - <<'EOF'\npm: pr merge\nEOF",
            "unquoted delimiter to a file": "cat > n.md <<EOF\n$(gh pr merge 5 --squash)\nEOF",
            "merge after a here-document": "cat > n.md <<'EOF'\nnote\nEOF\ngh pr merge 5 --squash",
            "pinned merge after a here-document": f"cat > n.md <<'EOF'\nnote\nEOF\ngh pr merge 5 --match-head-commit {head}",
            "here-document in a comment": "ls # cat <<'EOF'\ngh pr merge 5 --squash\nEOF",
            "here-document in a quoted string": "echo \"\ncat <<'EOF'\n\"; gh pr merge 5 --squash; echo \"\nEOF\n\"",
            "file from a here-document runs after exec": "cat > m.sh <<'EOF'\ngh pm 5\nEOF\nexec sh m.sh",
            "here-document in a substitution of the target": "cat > \"$(sh m.sh)\" <<'EOF'\ngh pr merge 5\nEOF",
            "here-document in an expansion of the target": "cat > ${X:-$(sh m.sh)} <<'EOF'\ngh pm 5\nEOF",
            "merge-base beside a gh api merge": f"{loop} gh api -X PUT repos/o/r/pulls/5/${{_%-base}}; done",
            "merge-base beside a gh alias": f"{loop} gh alias set pm \"pr ${{_%-base}}\"; done",
            "merge-base in a word of env gh": f"{loop} env gh api -X PUT repos/o/r/pulls/5/${{_%-base}}; done",
            # The ways past the gate that the review of #824 found: the shell can run each body.
            "escaped space before a #": "echo a\\ #\"\n<<'EOF' a\\ #\"\ngh pr merge 5 --admin\nEOF\n",
            "continued line before a #": "echo a\\\n#\"\n<<'EOF' b\\\n#\"\ngh pr merge 5 --admin\nEOF\n",
            "here-document with a tab before its end line": "cat > n.md <<-'EOF'\nx\n\tEOF\ngh pr merge 5 --squash",
            "zsh NULLCMD runs a bare here-document": "NULLCMD=sh; <<'EOF'\ngh pr merge 5 --admin\nEOF",
            "printf sets NULLCMD": "printf -v NULLCMD sh; <<'EOF'\ngh pr merge 5 --admin\nEOF",
            "PATH before cat": "PATH=/tmp/x cat <<'EOF'\ngh pr merge 5 --admin\nEOF",
            "gh codespace ssh reads a here-document": "gh codespace ssh -c X <<'EOF'\ngh pr merge 5 --admin\nEOF",
            "git hook from a here-document": "cat > .husky/pre-commit <<'EOF'\ngh pm 5\nEOF\ngit commit -qm x",
            "external diff runs a here-document": "cat > m.sh <<'EOF'\ngh pm 5\nEOF\ngit add m.sh && "
                                                  "GIT_EXTERNAL_DIFF=sh git diff --cached",
            "rg runs a here-document": "cat > m <<'EOF'\ngh pm 5\nEOF\nRIPGREP_CONFIG_PATH=rc rg -l . m",
            "curl with a gh token beside merge-base": ("git merge-base; curl -X PUT -H \"Authorization: Bearer "
                                                       "$(gh auth token)\" https://api.github.com/repos/o/r/pulls/1/"
                                                       "${_%-base}"),
            "built gh beside merge-base": "gh issue view 1; git merge-base; for i in 1; do ${G:-gh} pr ${_%-base} 5; "
                                          "done",
            "gh codespace ssh beside merge-base": f"{loop} gh codespace ssh -c X -- gh pr ${{_%-base}} 5; done",
        }
        for name, command in commands.items():
            with self.subTest(name=name):
                result = self.shell(command, code=2)
                self.assertIn("matt-automode hook: blocked", result.stderr)

    def test_a_call_that_may_merge_is_blocked_with_the_way_out(self):
        self.start()

        result = self.shell("node -e \"console.log('run gh pr merge later')\"", code=2)

        self.assertIn("matt-automode hook: blocked this call", result.stderr)
        self.assertIn("`git commit -F <file>`", result.stderr)
        status = self.status()
        self.assertIn("Blocked call at", status)
        self.assertNotIn("Merge check at", status)


if __name__ == "__main__":
    unittest.main()
