<p align="center">
  <img src="https://github.com/combinatrix-ai/tempula/blob/main/img/tempula.png?raw=true" width="160" alt="A smiling shrimp tempura">
</p>

<h1 align="center">tempula</h1>

<p align="center">Named temporary files without the surprises.</p>

## Why tempula?

My image converter needs a config file.

```python
import tempfile
from pathlib import Path

with tempfile.NamedTemporaryFile(suffix=".json") as f:
    config = Path(f.name)

assert not config.exists()  # I saved the name. Where's the file?
```

Okay, let's try `delete=False`.

```python
# write_config.py
from tempfile import NamedTemporaryFile
from pathlib import Path

with NamedTemporaryFile(suffix=".json", delete=False) as f:
    f.write(b'{"quality": 85}')
    config = Path(f.name)

assert config.exists()  # Ready for the converter.
print(config)
```

```console
$ config=$(python write_config.py)
$ ls "$config"
/tmp/tmpabc123.json
```

Wait, it's *still* there? Same script, with `from tempula import NamedTemporaryFile`:

```console
$ config=$(python write_config.py)
$ ls "$config"
ls: /tmp/tmpxyz789.json: No such file or directory
```

tempula keeps the file after `with` and removes it when the script exits normally.

## Installation

Requires Python 3.10 or later and has no runtime dependencies.

```sh
python -m pip install tempula
```

From a local checkout, use `python -m pip install .`.

## How the cleanup options compare

You saved the filename so another tool can read it later. **Is the file still
on disk?** Read each row from left to right, assuming you never delete it yourself.

| How you made the file | You call `f.close()` inside `with` | You leave the `with` block | The script finishes normally |
| --- | --- | --- | --- |
| `tempfile.NamedTemporaryFile()` | Gone | Gone | Gone |
| `tempfile.NamedTemporaryFile(delete_on_close=False)` (Python 3.12+) | Still there | Gone | Gone |
| `tempfile.NamedTemporaryFile(delete=False)` | Still there | Still there | Still there |
| `tempula.NamedTemporaryFile()` | Still there | Still there | Gone |

With tempula, you can also call `tempula.cleanup()` to delete the file sooner.

[Python’s NamedTemporaryFile documentation](https://docs.python.org/3/library/tempfile.html#tempfile.NamedTemporaryFile)

## Choosing a resource

| Call | What you get | What gets cleaned up |
| --- | --- | --- |
| `f = tempula.NamedTemporaryFile()` | A file object. Pass `f.name` to tools that take a filename. | By default, `f.close()` leaves the file on disk until cleanup. With `delete=True`, closing `f` also deletes the file. |
| `fd, path = tempula.mkstemp()` | An integer file descriptor and a path string. | You close `fd` with `os.close(fd)` or a context around `os.fdopen(fd)`. tempula removes the file at cleanup. |
| `path = tempula.mkdtemp()` | A directory path string. | tempula removes the directory and its contents at cleanup. |

All three accept `prefix`, `suffix`, `dir`, and an optional string `key`.
A directory or file path is absolute. A key is unique within a manager.
Reusing a registered key raises `KeyError`. Use `get(key)` to retrieve the original
return value (the path for `mkstemp`), or `None` if the key is absent.
`exists(key)` checks registration. `list_all()` maps registered keys to paths.

## Controlling cleanup

Module-level functions share a manager. For a batch or a long-running service,
create a separate manager and clean up just that batch.

```python
from pathlib import Path

import tempula

batch = tempula.tempula()
try:
    output = Path(batch.mkdtemp(key="output"))
    (output / "result.txt").write_text("ready", encoding="utf-8")
    assert batch.get("output") == str(output)
finally:
    batch.cleanup()
```

- Set `base=` on a manager or pass `dir=` at creation. The module-level manager
  reads `tempula_BASEDIR` on import. Use a directory whose entries only trusted
  users can replace. On POSIX, tempula checks ownership and write permissions
  along the path and accepts standard sticky temporary directories such as `/tmp`.
  On Windows, choose a directory protected by the appropriate ACLs.
- A manual cleanup attempts every tracked entry. If removal fails, it raises
  the first OS error and keeps failed entries for retry. Close any external
  handles before retrying, especially on Windows.
- A child process starts with its own empty registry, including after `fork`.
  Share a path explicitly and keep its owner alive until all readers finish.
  In worker processes that bypass normal interpreter shutdown, use
  `try/finally` and call `cleanup()` in the worker.
- Automatic cleanup uses Python's `atexit`. Forced termination, a crash, or
  `os._exit()` can leave files behind. Use `autoclean=False` on a separate
  manager if the application will always manage cleanup explicitly.

## Development

Run `./test.sh` with [uv](https://docs.astral.sh/uv/) installed. CI builds
the source distribution and wheel, installs the wheel into clean environments,
and runs the tests there. The release workflow publishes those same artifacts
using PyPI Trusted Publishing and the GitHub environment `pypi`.

## License

MIT
