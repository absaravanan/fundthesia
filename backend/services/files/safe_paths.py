"""Open task artifacts without following a symlink at any path component."""
import os
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path


@contextmanager
def file_beneath(root: Path, path: Path, *, write=False):
    relative = path.absolute().relative_to(root.absolute())
    if not relative.parts or any(p in (".", "..") for p in relative.parts):
        raise ValueError("invalid artifact path")
    with ExitStack() as stack:
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        stack.callback(os.close, directory)
        for part in relative.parts[:-1]:
            directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            stack.callback(os.close, directory)
        flags = (os.O_WRONLY | os.O_CREAT | os.O_TRUNC) if write else os.O_RDONLY
        descriptor = os.open(relative.parts[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
        stack.callback(os.close, descriptor)
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("artifact must be a regular file")
        # dup lets the text wrapper own its descriptor while ExitStack owns the original.
        with os.fdopen(os.dup(descriptor), "w" if write else "r", encoding="utf-8", errors="replace") as file:
            yield file


def read_text(root: Path, path: Path, max_chars=-1) -> str:
    with file_beneath(root, path) as file:
        return file.read(max_chars)


def write_text(root: Path, path: Path, text: str) -> None:
    with file_beneath(root, path, write=True) as file:
        file.write(text)
