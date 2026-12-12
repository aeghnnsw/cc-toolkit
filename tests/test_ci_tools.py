"""Run the CI test tool steps in Bash without installing packages."""
from pathlib import Path
import subprocess
import tempfile
import unittest


WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/ci.yml'


def step(name):
    block = WORKFLOW.read_text().split(f'- name: {name}\n', 1)[1].split('\n\n', 1)[0]
    return block.split('run: ', 1)[1].removeprefix('|\n')


class TestTools(unittest.TestCase):
    def install(self, fail='none'):
        # Model an unavailable third-party feed. Both operations must exclude it.
        setup = """
            sudo() {
                echo "$@"
                [[ "$1" == apt-get ]] || return 1
                [[ " $* " == *" -o Dir::Etc::sourcelist=/etc/apt/sources.list.d/ubuntu.sources "* ]] || return 100
                [[ " $* " == *" -o Dir::Etc::sourceparts=/dev/null "* ]] || return 100
                if [[ " $* " == *" $FAIL "* ]]; then return 100; fi
            }
            ls() { echo /usr/lib/postgresql/16/bin; }
        """
        return subprocess.run(['/bin/bash', '-e', '-c', setup + step('Install the Linux test tools')],
                              env={'FAIL': fail, 'GITHUB_PATH': '/dev/null'}, capture_output=True, text=True)

    def test_install_uses_only_ubuntu_when_another_feed_is_down(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        update, install = result.stdout.splitlines()
        self.assertIn('update', update.split())
        self.assertIn('install', install.split())
        self.assertIn('zsh', install.split())
        self.assertIn('jq', install.split())

    def test_ubuntu_errors_stop_the_step(self):
        for operation in ('update', 'install'):
            with self.subTest(operation=operation):
                self.assertEqual(self.install(fail=operation).returncode, 100)

    def test_every_tool_is_required(self):
        tools = 'git jq lsof python3 uv zsh initdb pg_ctl psql'.split()
        check = step('Check the test tools')
        for missing in [None, *tools]:
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as folder:
                for tool in tools:
                    if tool != missing:
                        (Path(folder) / tool).symlink_to('/bin/bash')
                result = subprocess.run(['/bin/bash', '-e', '-c', check], env={'PATH': folder},
                                        capture_output=True, text=True)
                if missing:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(missing, result.stderr)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
