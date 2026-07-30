"""Tests for the DM message_id -> chat_id index."""

from dm_index import DmIndex


def test_put_then_get(tmp_path):
    idx = DmIndex(str(tmp_path))
    idx.put(21691, 7869659098)
    assert idx.get(21691) == 7869659098


def test_miss_returns_none(tmp_path):
    assert DmIndex(str(tmp_path)).get(999999) is None


def test_put_is_idempotent(tmp_path):
    idx = DmIndex(str(tmp_path))
    idx.put(1, 100)
    idx.put(1, 100)
    assert idx.get(1) == 100


def test_put_last_write_wins(tmp_path):
    idx = DmIndex(str(tmp_path))
    idx.put(1, 100)
    idx.put(1, 200)
    assert idx.get(1) == 200


def test_survives_reopen(tmp_path):
    # The daemon restarts; an index that only lived in memory would answer
    # "miss" for every message sent before the restart.
    DmIndex(str(tmp_path)).put(42, 7869659098)
    assert DmIndex(str(tmp_path)).get(42) == 7869659098


def test_put_many(tmp_path):
    idx = DmIndex(str(tmp_path))
    idx.put_many([(1, 10), (2, 20)])
    assert idx.get(1) == 10 and idx.get(2) == 20


def test_put_many_empty_is_noop(tmp_path):
    idx = DmIndex(str(tmp_path))
    idx.put_many([])
    assert idx.get(1) is None


def test_lives_under_the_adapter_namespace(tmp_path):
    # data_dir is shared by every adapter — core hands the same one to all of
    # them — so the file has to sit under adapters/telegram/ rather than at the
    # root, and the directory has to be created before sqlite3 opens it.
    DmIndex(str(tmp_path)).put(1, 100)
    assert (tmp_path / "adapters" / "telegram" / "dm-index.db").exists()
