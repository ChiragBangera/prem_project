"""What is already here is left alone: a match is kept in one place, and reading or finding it again rewrites nothing."""

from __future__ import annotations

import json
import os
import time

import pytest

from app.data import matchclock
from app.data.store import Store
from app.events import counters as C
from app.events import raw as R
from app.events import silver as SV
from app.events.fetch import read_targets
from app.events.store import EventStore

from .test_events_fetch import FakeReader, games, raw_doc, reader_for, run
from .test_matchday_follow import ROUND_TWO, events_on, make
from .test_matchday_follow import run as go_run


@pytest.fixture()
def events(tmp_path):
    store = Store(tmp_path / "s.sqlite")
    yield EventStore(store)
    store.close()


def stamps(events, gid=1):
    return [events.store.meta(kind, f"EPL:2025:{gid}")[0] for kind in (R.RAW_KIND, SV.SILVER_KIND, C.GOLD_KIND)]


def download(tmp_path, gid, doc, *, age=3600.0):
    """A page in the event reader's own cache, downloaded ``age`` seconds ago."""
    folder = tmp_path / "soccerdata" / "data" / "WhoScored" / "events" / "ENG-Premier League_2526"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{gid}.json"
    path.write_text(json.dumps(doc))
    os.utime(path, (time.time() - age, time.time() - age))
    return path


# ------------------------------------------------------------------ the same page again


def test_the_same_page_again_rewrites_nothing_and_a_corrected_one_replaces_it(events):
    events.ingest("EPL", 2025, 1, raw_doc(passes=40), fetched_at=100.0)
    before, version = stamps(events), events.version("EPL", 2025)
    assert events.ingest("EPL", 2025, 1, raw_doc(passes=40), fetched_at=200.0) == "final"
    assert stamps(events) == before and events.version("EPL", 2025) == version          # nothing built on the season is worked out again
    assert events.ingest("EPL", 2025, 1, raw_doc(passes=41), fetched_at=300.0) == "final"
    assert events.gold("EPL", 2025, 1)["teams"][0]["c"]["passes"] == 41 and events.version("EPL", 2025) != version


def test_the_same_page_again_still_ends_the_provisional_one_and_mends_a_missing_layer(events):
    events.ingest("EPL", 2025, 1, raw_doc(passes=40))
    events.store.put(R.LIVE_KIND, "EPL:2025:1", {**raw_doc(passes=10), "elapsed": "HT", "statusCode": 3}, source=R.SOURCE)
    events.store.delete(C.GOLD_KIND)
    assert events.ingest("EPL", 2025, 1, raw_doc(passes=40)) == "final"
    assert events.raw.live("EPL", 2025, 1) is None and events.store.meta(C.GOLD_KIND, "EPL:2025:1") is not None


def test_adopting_a_page_leaves_the_other_matches_of_the_season_alone(events, tmp_path):
    events.ingest("EPL", 2025, 101, raw_doc(passes=1), fetched_at=100.0)
    before = stamps(events, 101)
    download(tmp_path, 100, raw_doc(passes=1))
    run(events, reader_for(tmp_path, 2), tmp_path)
    assert events.match_ids("EPL", 2025) == [100, 101] and stamps(events, 101) == before
    assert events.store.meta(C.GOLD_KIND, "EPL:2025:100") is not None


# ------------------------------------------------------------------ one copy on disk


def test_a_stored_match_does_not_keep_its_download_as_well(events, tmp_path):
    reader = reader_for(tmp_path, 3, half=[101])
    run(events, reader, tmp_path)
    left = {p.stem for p in (reader.data_dir / "events").rglob("*.json")}
    assert events.match_ids("EPL", 2025) == [100, 102] and left == {"101"}               # 101 is not over yet: its page is still needed


def test_a_match_read_at_full_time_does_not_keep_its_download_either(events, tmp_path):
    reader = FakeReader(games(1), tmp_path)
    target = {"fixture": 9, "kickoff": "2025-08-01 00:00:00", "home": "Reds", "away": "Blues", "moment": "ft", "game": 100}
    out = read_targets(events, "EPL", 2025, [target], data_dir=tmp_path, reader=reader, pause=0, sleep=lambda s: None, log=lambda m: None)
    assert out["final"] == 1 and events.has_match("EPL", 2025, 100) and not list((reader.data_dir / "events").rglob("*.json"))


def test_only_copies_the_store_can_give_back_are_deleted(events, tmp_path):
    kept, gone, new = (download(tmp_path, gid, raw_doc(passes=1), age=age) for gid, age in ((1, 3600), (2, 3600), (3, 5)))
    for gid in (1, 2, 3):
        events.raw.put("EPL", 2025, gid, raw_doc(passes=1))
    with events.store._lock:
        events.store._db.execute("UPDATE payload SET body=? WHERE kind=? AND key=?", (b"damaged", R.RAW_KIND, "EPL:2025:1"))
        events.store._db.commit()
    freed = R.reclaim(events.store, tmp_path, older_than=time.time() - 600)
    assert freed["deleted"] == 1 and kept.exists() and not gone.exists() and new.exists()      # the last may be a page being read right now


# ------------------------------------------------------------------ the updater


def test_a_cycle_clears_second_copies_but_never_while_the_event_reader_is_at_work(tmp_path):
    async def body():
        wb = make(tmp_path)
        try:
            wb.events.raw.put("EPL", 2025, 55, raw_doc(passes=1))
            second, waiting = download(tmp_path, 55, raw_doc(passes=1)), download(tmp_path, 56, raw_doc(passes=1))

            class Alive:
                returncode = None

            result = {"errors": []}
            wb.auto._proc = Alive()
            try:
                await wb.auto._housekeeping(result)
            finally:
                reading, wb.auto._proc = wb.auto._proc, None
            assert reading.returncode is None
            assert second.exists() and wb.events.match_ids("EPL", 2025) == [55]             # it may be about to store that page itself
            await wb.auto._housekeeping(result)
            assert not second.exists() and not waiting.exists() and wb.events.match_ids("EPL", 2025) == [55, 56]
            assert result["adopted"] == 1 and result["cleared"] == 2 and any("second cop" in e["msg"] for e in wb.auto._log)
        finally:
            await wb.close()

    go_run(body())


def test_a_finished_match_that_is_stored_is_not_read_again_at_full_time(tmp_path, monkeypatch):
    async def body():
        wb, spawned = make(tmp_path), []
        events_on(wb, monkeypatch, spawned)
        try:
            await wb.repo.league("EPL", 2026)
            now = ROUND_TWO + matchclock.FT_READ + 60
            due, _later = wb.auto.matchday(now)
            assert {t["fixture"] for t in due[("EPL", 2026)]} == {1002, 1003}
            ls = wb.repo.cached_league("EPL", 2026)
            rows = [{"game": 500 + f.id, "dt": f.dt, "home": f.home, "away": f.away, "home_id": 1, "away_id": 2, "hg": None, "ag": None, "done": False} for f in ls.fixtures]
            assert wb.events.put_list("EPL", 2026, rows, fetched_at=time.time())
            wb.events.raw.put("EPL", 2026, 1502, raw_doc(passes=1))                          # the catching-up run got to it first
            due, _later = wb.auto.matchday(now)
            assert {t["fixture"] for t in due[("EPL", 2026)]} == {1003}
        finally:
            await wb.close()

    go_run(body())
