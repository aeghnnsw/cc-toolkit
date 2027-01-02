"""The atomic write of a JSON state file, and an exclusive lock on a lock file."""
from __future__ import annotations

import contextlib
import json
import os
import tempfile


def write_json(path: str, data: dict) -> None:
    """Replace the JSON file at `path` in one step, through the temporary file .<stem>.<random>.tmp beside it."""
    write_text(path, json.dumps(data, indent=1) + "\n")


def write_text(path: str, content: str) -> None:
    """Replace a UTF-8 file atomically beside the original."""
    folder, name = os.path.split(path)
    descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=f".{os.path.splitext(name)[0]}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


@contextlib.contextmanager
def locked(folder: str, name: str, wait: bool = True):
    """Hold an exclusive lock on the lock file `name` in `folder`, and make the file when it does not exist. Without
    `wait`, a busy lock raises BlockingIOError."""
    import fcntl

    with open(os.path.join(folder, name), "a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
