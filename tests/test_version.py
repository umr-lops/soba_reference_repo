"""The library version recorded in the files: one value per run, even when git is slow."""

import subprocess

import pytest

from soba_reference_repo import version


@pytest.fixture(autouse=True)
def fresh_cache():
    version.library_version.cache_clear()
    yield
    version.library_version.cache_clear()


def test_git_is_asked_once_per_run(monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append(kwargs["timeout"])
        return subprocess.CompletedProcess(command, 0, stdout="v1.0-3-gabc1234-dirty\n")

    monkeypatch.setattr(subprocess, "run", run)
    assert version.library_version() == "commit v1.0-3-gabc1234-dirty"
    assert version.library_version() == "commit v1.0-3-gabc1234-dirty"
    assert calls == [version.GIT_TIMEOUT]


def test_a_slow_git_gives_the_same_fallback_to_every_file(monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(version, "version", lambda name: "0.3.0")
    assert [version.library_version() for _ in range(3)] == ["version 0.3.0"] * 3
    assert len(calls) == 1


def test_without_git_nor_distribution_the_version_is_unknown(monkeypatch):
    def run(command, **kwargs):
        raise FileNotFoundError("git")

    def missing(name):
        raise version.PackageNotFoundError(name)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(version, "version", missing)
    assert version.library_version() == "unknown"


def test_the_former_path_gives_the_same_function():
    from soba_reference_repo import pdf_support

    assert pdf_support.library_version is version.library_version
