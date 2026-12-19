"""Process lock. The operating system releases it when the file closes or the process dies."""
import os

if os.name == "nt":
    import msvcrt

    def _lock(file):
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
else:
    import fcntl

    def _lock(file):
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


def acquire(path):
    """Return the locked file, or None if another process holds it."""
    file = open(path, "a")
    try:
        file.seek(0)
        _lock(file)
    except OSError:
        file.close()
        return None
    return file
