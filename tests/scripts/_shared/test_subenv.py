"""scripts/_shared/_subenv.py::child_env builds child envs from names only."""

from __future__ import annotations

import pytest

from scripts._shared._subenv import APPTAINER_NAMES, BASE_NAMES, child_env

SOURCE = {
    "PATH": "/usr/bin:/bin",
    "HOME": "/home/u",
    "LANG": "C.UTF-8",
    "SCITEX_STORE_DSN": "postgresql:///db?host=/run/pg",
    "APPTAINER_TMPDIR": "/scratch/t",
    "APPTAINER_BIND": "/secret:/secret",
    "GH_TOKEN": "canary-not-a-real-token",
    "UNRELATED": "x",
}


def test_base_names_only_by_default():
    # Arrange
    src = SOURCE
    # Act
    got = child_env(source=src)
    # Assert
    assert got == {"PATH": "/usr/bin:/bin", "HOME": "/home/u", "LANG": "C.UTF-8"}


def test_named_vars_pass_and_unknown_vars_never_do():
    # Arrange
    names = ("SCITEX_STORE_DSN", *APPTAINER_NAMES)
    # Act
    got = child_env(*names, source=SOURCE)
    # Assert
    assert (
        got["SCITEX_STORE_DSN"] == SOURCE["SCITEX_STORE_DSN"]
        and got["APPTAINER_TMPDIR"] == "/scratch/t"
        and not {"GH_TOKEN", "APPTAINER_BIND", "UNRELATED"} & got.keys()
    )


def test_extra_sets_values_and_none_removes_a_name():
    # Arrange
    extra = {"PYTHONPATH": "/repo", "HOME": None, "N": 3}
    # Act
    got = child_env(extra=extra, source=SOURCE)
    # Assert
    assert got == {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONPATH": "/repo", "N": "3"}  # fmt: skip


def test_apptainer_names_never_include_binds_or_container_env():
    # Arrange
    names = set(APPTAINER_NAMES) | set(BASE_NAMES)
    # Act
    leaking = {
        n for n in names if n in {"APPTAINER_BIND", "SINGULARITY_BIND"} or "ENV_" in n
    }
    # Assert
    assert leaking == set()


@pytest.mark.parametrize("bad", ["", "A=B", "PG*", None])
def test_bad_names_are_rejected(bad):
    # Arrange
    names = (bad,)
    # Act
    try:
        child_env(*names, source=SOURCE)
        raised = False
    except ValueError:
        raised = True
    # Assert
    assert raised
