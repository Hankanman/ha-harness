"""Tests for replacing an instance with ``--force``."""

from __future__ import annotations

from harness import instance as instance_module


def test_replacing_an_instance_stops_it_first(tmp_path, monkeypatch) -> None:
    path = tmp_path / "old"
    path.mkdir()
    (path / instance_module.MARKER).write_text('{"pid": 4242}')
    stopped = []
    monkeypatch.setattr(
        instance_module.Instance,
        "stop",
        lambda self: stopped.append((self.meta["pid"], self.path.exists())),
    )

    instance_module.Instance.create(
        path,
        profile_name="single",
        days=0,
        seed=1,
        time_zone="UTC",
        port=8123,
        force=True,
    )

    # Stopped while its folder was still there.
    assert stopped == [(4242, True)]
