import pytest

from mizan.store import RunNotFound, Store

from .conftest import make_case, make_run


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "nested" / "dir" / "runs.db")


def run(run_id: str, suite: str = "s", n: int = 3):
    return make_run(run_id, [make_case(f"c{i}") for i in range(n)], suite=suite)


def test_round_trip_keeps_traces(store):
    r = run("a")
    store.save(r)
    back = store.get("a")
    assert back == r
    assert back.cases[0].attempts[0].output.answer == "x"


def test_get_missing_raises(store):
    with pytest.raises(RunNotFound):
        store.get("nope")


def test_list_is_newest_first_and_filters_by_suite(store):
    for i, s in enumerate(["s", "s", "other"]):
        r = run(f"r{i}", s)
        r.created_at = f"2026-01-0{i + 1}T00:00:00+00:00"
        store.save(r)
    assert [x.id for x in store.list()] == ["r2", "r1", "r0"]
    assert [x.id for x in store.list("s")] == ["r1", "r0"]
    assert len(store.list(limit=1)) == 1


def test_only_one_baseline_per_suite(store):
    for rid, suite in [("a", "s"), ("b", "s"), ("c", "other")]:
        store.save(run(rid, suite))
    store.set_baseline("a")
    store.set_baseline("c")
    store.set_baseline("b")
    assert store.baseline("s").id == "b"
    assert store.baseline("other").id == "c"
    assert store.get("a").is_baseline is False
    assert [x.id for x in store.list("s") if x.is_baseline] == ["b"]


def test_latest_can_exclude_a_run(store):
    a, b = run("a"), run("b")
    a.created_at, b.created_at = "2026-01-01T00:00:00+00:00", "2026-01-02T00:00:00+00:00"
    store.save(a)
    store.save(b)
    assert store.latest("s").id == "b"
    assert store.latest("s", exclude_id="b").id == "a"
    assert store.latest("missing") is None


def test_delete(store):
    store.save(run("a"))
    store.delete("a")
    with pytest.raises(RunNotFound):
        store.get("a")
    with pytest.raises(RunNotFound):
        store.delete("a")


def test_resolve_references(store, tmp_path):
    store.save(run("a"))
    store.set_baseline("a")
    assert store.resolve("latest", "s").id == "a"
    assert store.resolve("baseline", "s").id == "a"
    assert store.resolve("a").id == "a"

    exported = tmp_path / "run.json"
    exported.write_text(run("from_file").model_dump_json(), encoding="utf-8")
    assert store.resolve(str(exported)).id == "from_file"


def test_resolve_errors_are_actionable(store):
    with pytest.raises(RunNotFound, match="mizan run"):
        store.resolve("latest")
    store.save(run("a"))
    with pytest.raises(RunNotFound, match="No baseline"):
        store.resolve("baseline", "s")
    with pytest.raises(RunNotFound, match="suite is needed"):
        store.resolve("baseline")
