import atexit
import logging
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

logger = logging.getLogger(__name__)


def _trusted_directory(directory):
    path = Path(directory).resolve(strict=True)
    if os.name == "posix":
        for parent in (*reversed(path.parents), path):
            info = parent.stat()
            if info.st_uid not in (0, os.geteuid()) or (
                info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX
            ):
                raise PermissionError(f"Untrusted temporary directory: {parent}")
    return path


@dataclass(eq=False)
class _Entry:
    path: Path
    identity: os.stat_result
    key: str | None
    directory: bool = False
    handle: object = None


class _NamedFile:
    def __init__(self, file, manager, entry, delete):
        self._file = file
        self._manager = manager
        self._entry = entry
        self._delete = delete
        self._pid = os.getpid()

    def __getattr__(self, name):
        return getattr(self._file, name)

    def __iter__(self):
        return self

    def __next__(self):
        return next(self._file)

    def __enter__(self):
        self._file.__enter__()
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._file.close()
        if self._delete and self._pid == os.getpid():
            self._manager._discard(self._entry)


class tempula:
    def __init__(self, base=None, autoclean=True, policy="error"):
        if policy != "error":
            raise ValueError("Duplicate keys require an explicit get()")
        self.base = Path(base).absolute() if base is not None else None
        self._reset()
        if autoclean:
            atexit.register(self._cleanup_at_exit)

    def _reset(self):
        self._lock = RLock()
        self._entries = {}
        self._keys = {}
        self._pid = os.getpid()

    def _process_lock(self):
        if self._pid != os.getpid():
            self._reset()
        return self._lock

    def _location(self, directory, prefix, suffix, key):
        if key in self._keys:
            raise KeyError(f"Duplicate temporary resource key: {key!r}")
        for part in (prefix, suffix):
            if Path(part).name != part or Path(part).drive:
                raise ValueError("prefix and suffix must be filename fragments")
        if directory is None:
            directory = self.base or tempfile.gettempdir()
        return _trusted_directory(directory)

    def _track(self, entry, value):
        logger.debug("Tracking %s", entry.path)
        self._entries[entry] = None
        if entry.key is not None:
            self._keys[entry.key] = value

    def mkdtemp(self, suffix="", prefix="", dir=None, key=None):
        with self._process_lock():
            base = self._location(dir, prefix, suffix, key)
            name = tempfile.mkdtemp(suffix=suffix, prefix=prefix, dir=base)
            self._track(_Entry(Path(name), os.lstat(name), key, directory=True), name)
            return name

    def mkstemp(self, suffix="", prefix="", dir=None, key=None, text=False):
        with self._process_lock():
            base = self._location(dir, prefix, suffix, key)
            fd, name = tempfile.mkstemp(suffix=suffix, prefix=prefix, dir=base, text=text)
            self._track(_Entry(Path(name), os.fstat(fd), key), name)
            return fd, name

    def NamedTemporaryFile(self, mode="w+b", buffering=-1, encoding=None, newline=None,
                           suffix="", prefix="", dir=None, delete=False, key=None, errors=None):
        with self._process_lock():
            base = self._location(dir, prefix, suffix, key)
            file = tempfile.NamedTemporaryFile(
                mode=mode, buffering=buffering, encoding=encoding, newline=newline,
                suffix=suffix, prefix=prefix, dir=base, delete=False, errors=errors,
            )
            entry = _Entry(Path(file.name), os.fstat(file.fileno()), key, handle=file)
            wrapped = _NamedFile(file, self, entry, delete)
            self._track(entry, wrapped)
            return wrapped

    def get(self, key):
        with self._process_lock():
            return self._keys.get(key)

    def exists(self, key):
        with self._process_lock():
            return key in self._keys

    def list_all(self):
        with self._process_lock():
            return {e.key: str(e.path) for e in self._entries if e.key is not None}

    def _discard(self, entry):
        with self._process_lock():
            if entry not in self._entries:
                return
            if entry.handle is not None:
                entry.handle.close()
            try:
                parent = _trusted_directory(entry.path.parent)
                if parent != entry.path.parent:
                    raise PermissionError(f"Temporary directory moved: {entry.path.parent}")
                current = entry.path.lstat()
            except FileNotFoundError:
                pass
            else:
                if not os.path.samestat(current, entry.identity):
                    raise PermissionError(f"Temporary path was replaced: {entry.path}")
                if entry.directory:
                    shutil.rmtree(entry.path)
                else:
                    entry.path.unlink()
            logger.debug("Cleaned up %s", entry.path)
            del self._entries[entry]
            if entry.key is not None:
                del self._keys[entry.key]

    def cleanup(self):
        with self._process_lock():
            first_error = None
            for entry in reversed(tuple(self._entries)):
                try:
                    self._discard(entry)
                except OSError as exc:
                    logger.warning("Could not clean up %s: %s", entry.path, exc)
                    if first_error is None:
                        first_error = exc
            if first_error is not None:
                raise first_error

    def _cleanup_at_exit(self):
        if self._pid == os.getpid():
            try:
                self.cleanup()
            except OSError:
                pass  # Each failed entry has already been logged.


_default = tempula(base=os.environ.get("tempula_BASEDIR"))
mkdtemp = _default.mkdtemp
mkstemp = _default.mkstemp
NamedTemporaryFile = _default.NamedTemporaryFile
get = _default.get
exists = _default.exists
list_all = _default.list_all
cleanup = _default.cleanup


def verbosity(flag):
    logger.setLevel(logging.DEBUG if flag else logging.WARNING)
    if flag and not logger.handlers:
        logger.addHandler(logging.StreamHandler())
