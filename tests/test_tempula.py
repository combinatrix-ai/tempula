import multiprocessing as mp
import os
import subprocess
import sys
from pathlib import Path

import pytest

import tempula


@pytest.fixture
def manager(tmp_path):
    manager = tempula.tempula(base=tmp_path)
    yield manager
    manager.cleanup()


def test_readme_examples(tmp_path):
    readme = Path(__file__).resolve().parents[1] / "README.md"
    blocks = readme.read_text(encoding="utf-8").split("```python\n")[1:]
    first, config_script, batch = [block.split("```", 1)[0] for block in blocks]
    exec(first, {})
    exec(batch, {})

    env = {**os.environ, **dict.fromkeys(("TEMP", "TMP", "TMPDIR", "tempula_BASEDIR"), str(tmp_path))}
    for module in ("tempfile", "tempula"):
        script = config_script.replace("from tempfile import", f"from {module} import")
        result = subprocess.run([sys.executable, "-c", script], env=env,
                                capture_output=True, text=True, check=True)
        path = Path(result.stdout.strip())
        assert path.parent == tmp_path.resolve()
        assert path.exists() == (module == "tempfile")


def test_normal_exit(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-c", "import tempula; print(tempula.mkdtemp())"],
        env={**os.environ, "tempula_BASEDIR": str(tmp_path)},
        capture_output=True, text=True, check=True,
    )
    path = Path(proc.stdout.strip())
    assert path.parent == tmp_path.resolve()
    assert not path.exists()


def test_returned_descriptor_belongs_to_caller(manager, tmp_path):
    fd, name = manager.mkstemp()
    os.close(fd)
    with (tmp_path / "other").open("wb") as other:
        if other.fileno() != fd:
            os.dup2(other.fileno(), fd)
        try:
            manager.cleanup()
            os.write(fd, b"still open")
            assert not Path(name).exists()
        finally:
            if other.fileno() != fd:
                os.close(fd)


def test_key_lifetime(manager):
    with manager.NamedTemporaryFile(delete=True, key="", mode="w+", errors="strict") as old:
        old.write("hello")
        assert manager.get("") is old
        assert manager.list_all() == {"": old.name}
        for create in (manager.mkdtemp, manager.mkstemp, manager.NamedTemporaryFile):
            with pytest.raises(KeyError):
                create(key="")
    assert not Path(old.name).exists()
    directory = manager.mkdtemp(key="")
    old.close()
    assert manager.get("") == directory


def test_cleanup_can_retry(manager, monkeypatch):
    path = Path(manager.mkdtemp(key="retry"))
    with monkeypatch.context() as patch:
        def busy(*args, **kwargs):
            raise PermissionError("busy")
        patch.setattr("shutil.rmtree", busy)
        with pytest.raises(PermissionError):
            manager.cleanup()
    assert manager.exists("retry")
    manager.cleanup()
    assert not path.exists()


def test_paths_survive_chdir(tmp_path, monkeypatch, manager):
    monkeypatch.chdir(tmp_path)
    name = manager.mkdtemp(dir=".")
    monkeypatch.chdir(tmp_path.parent)
    manager.cleanup()
    assert Path(name).is_absolute()
    assert not Path(name).exists()


def test_changed_identity_is_preserved(manager):
    path = Path(manager.mkdtemp(key="original"))
    moved = path.rename(path.with_suffix(".moved"))
    path.mkdir()
    try:
        with pytest.raises(PermissionError):
            manager.cleanup()
        assert path.is_dir()
    finally:
        path.rmdir()
        moved.rename(path)


@pytest.mark.skipif(os.name != "posix", reason="POSIX directory modes")
def test_requires_trusted_parent(tmp_path, manager):
    directory = tmp_path / "shared"
    directory.mkdir()
    directory.chmod(0o777)
    with pytest.raises(PermissionError):
        manager.mkdtemp(dir=directory)


def _worker(parent, base):
    assert not tempula.exists("parent")
    child = Path(tempula.mkdtemp(key="parent", dir=base))
    tempula.cleanup()
    assert not child.exists()
    assert Path(parent).is_dir()


@pytest.mark.parametrize("method", [m for m in ("spawn", "fork") if m in mp.get_all_start_methods()])
def test_process_owns_its_resources(tmp_path, method):
    parent = tempula.mkdtemp(key="parent", dir=tmp_path)
    proc = mp.get_context(method).Process(target=_worker, args=(parent, str(tmp_path)))
    try:
        proc.start()
        proc.join(20)
        if proc.is_alive():
            proc.terminate()
            proc.join()
        assert proc.exitcode == 0
        assert tempula.get("parent") == parent
    finally:
        tempula.cleanup()


@pytest.mark.skipif(not hasattr(os, "fork"), reason="requires fork")
def test_inherited_manager_and_handle(manager):
    handle = manager.NamedTemporaryFile(key="parent", delete=True)

    def worker():
        assert manager.get("parent") is None
        handle.close()
        child = Path(manager.mkdtemp(key="parent"))
        manager.cleanup()
        assert not child.exists()
        assert Path(handle.name).exists()

    proc = mp.get_context("fork").Process(target=worker)
    proc.start()
    proc.join(20)
    if proc.is_alive():
        proc.terminate()
        proc.join()
    assert proc.exitcode == 0
    assert manager.get("parent") is handle
    handle.close()
    assert not Path(handle.name).exists()
