"""Opening the store root without following a symlink (research R3).

Shared by the stores, so the path rules live in one place: every component of the root is opened
with ``O_NOFOLLOW`` relative to its parent descriptor, and a symlink anywhere is
``UNSAFE_STORE_PATH``.
"""

import errno
import os

from software_factory.errors import FactoryError, ReasonCode

DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def is_symlink_error(exc: OSError) -> bool:
    # Linux reports ELOOP for O_NOFOLLOW on a symlink; with O_DIRECTORY some kernels say ENOTDIR.
    return exc.errno in (errno.ELOOP, errno.ENOTDIR)


def open_root(path: str) -> int:
    """Open (creating as needed) the store root, walking it one component at a time.

    Every component is opened with O_NOFOLLOW relative to its parent fd, so a symlink at any
    level is ``UNSAFE_STORE_PATH`` and nothing is created behind one. Empty components
    (trailing or doubled slashes) and ``.`` are dropped. ``..`` needs no special case: it is
    opened relative to an already-verified real directory fd and is never itself a symlink.
    """
    parts = [part for part in path.split("/") if part not in ("", ".")]
    fd = os.open("/" if path.startswith("/") else ".", DIR_FLAGS)
    created = False
    try:
        for name in parts:
            created = False
            try:
                child = os.open(name, DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                    created = True
                    os.fsync(fd)  # make the new directory entry durable
                except FileExistsError:
                    pass  # lost a creation race; the NOFOLLOW open below still vets it
                child = os.open(name, DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                if is_symlink_error(exc):
                    raise FactoryError(ReasonCode.UNSAFE_STORE_PATH) from exc
                raise
            os.close(fd)
            fd = child
        if created:
            os.fchmod(fd, 0o700)  # independent of umask
    except BaseException:
        os.close(fd)
        raise
    return fd
