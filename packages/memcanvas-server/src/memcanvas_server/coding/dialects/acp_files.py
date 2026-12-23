"""Bounded workspace reads for ACP. Never send OS exception details to the peer."""

import os
import stat
from contextlib import ExitStack
from pathlib import Path

_MAX = 512 * 1024


def _read(root, path):
    if not path.is_relative_to(root) or path == root:
        raise ValueError
    with ExitStack() as stack:
        if os.open in os.supports_dir_fd:
            # Pin each resolved component to prevent symlink swaps between check and open.
            directory = None
            for part in (root, *path.relative_to(root).parts[:-1]):
                directory = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory
                )
                stack.callback(os.close, directory)
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            stream = stack.enter_context(os.fdopen(fd, "rb"))
        else:
            stream = stack.enter_context(path.open("rb"))
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX:
            raise ValueError
        data = stream.read(_MAX + 1)
        if len(data) > _MAX:
            raise ValueError
        return data.decode("utf-8")


def read_text_file(workdir, params):
    try:
        path = Path(params["path"])
        line, limit = params.get("line", 1), params.get("limit")
        if ".." in path.parts or type(line) is not int or line < 1:
            raise ValueError
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError
        root = workdir.resolve(strict=True)
        path = (root / path).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError
        content = _read(root, path)
        if line != 1 or limit is not None:
            end = None if limit is None else line - 1 + limit
            content = "".join(content.splitlines(keepends=True)[line - 1 : end])
        return {"result": {"content": content}}
    except (ValueError, TypeError, OSError, KeyError, RuntimeError):
        return {"error": {"code": -32602, "message": "Workspace file unavailable"}}
