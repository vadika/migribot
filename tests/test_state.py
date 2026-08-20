import datetime as dt
import json

from migri_watcher.state import WatchState, load_state, save_state


def test_new_then_seen():
    st = WatchState()
    today = dt.date(2026, 6, 3)
    assert st.is_new("k1") is True
    st.mark_seen("k1", today)
    assert st.is_new("k1") is False


def test_prune_removes_old_keys():
    st = WatchState()
    today = dt.date(2026, 6, 3)
    st.seen["old"] = (today - dt.timedelta(days=40)).isoformat()
    st.seen["fresh"] = today.isoformat()
    st.prune(today, window_days=30)
    assert "old" not in st.seen
    assert "fresh" in st.seen


def test_heartbeat_due_once_per_slot_per_day():
    st = WatchState()
    now = dt.datetime(2026, 6, 3, 9, 5)
    due = st.due_heartbeats(now, hours=(9, 21))
    assert 9 in due
    st.mark_heartbeat(9, now.date())
    assert 9 not in st.due_heartbeats(now, hours=(9, 21))
    later = dt.datetime(2026, 6, 3, 21, 1)
    assert 21 in st.due_heartbeats(later, hours=(9, 21))


def test_failure_alert_fires_once_at_threshold():
    st = WatchState()
    for _ in range(9):
        assert st.record_failure(threshold=10) is False
    assert st.record_failure(threshold=10) is True   # 10th -> alert
    assert st.record_failure(threshold=10) is False  # already alerted
    st.record_success()
    assert st.fail_count == 0


def test_roundtrip_persistence(tmp_path):
    path = tmp_path / "state.json"
    st = WatchState()
    st.mark_seen("k1", dt.date(2026, 6, 3))
    st.mark_heartbeat(9, dt.date(2026, 6, 3))
    save_state(st, path)
    st2 = load_state(path)
    assert st2.is_new("k1") is False
    assert 9 not in st2.due_heartbeats(dt.datetime(2026, 6, 3, 9, 5), hours=(9, 21))
