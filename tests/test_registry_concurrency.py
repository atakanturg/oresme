import multiprocessing

import pytest

from oresme.lab.registry import Registry


def _append_many(path: str, start: int, count: int) -> None:
    registry = Registry(__import__("pathlib").Path(path))
    for n in range(start, start + count):
        registry.append("parallel", worker=start, item=n)


def test_concurrent_process_appends_form_one_chain(tmp_path):
    path = tmp_path / "registry.jsonl"
    workers = 6
    per_worker = 20
    ctx = multiprocessing.get_context("spawn")
    processes = [ctx.Process(target=_append_many, args=(str(path), i * per_worker, per_worker))
                 for i in range(workers)]
    for process in processes:
        process.start()
    for process in processes:
        process.join(20)
        assert process.exitcode == 0

    registry = Registry(path)
    assert registry.verify() == (True, "ok")
    records = registry.records()
    assert len(records) == workers * per_worker
    assert [record["seq"] for record in records] == list(range(len(records)))


def test_append_refuses_invalid_chain_without_modifying_it(tmp_path):
    path = tmp_path / "registry.jsonl"
    registry = Registry(path)
    first = registry.append("first")
    second = {"seq": 1, "t": 0, "kind": "broken", "prev": "wrong", "hash": "bad"}
    path.write_text(__import__("json").dumps(first) + "\n" + __import__("json").dumps(second) + "\n")
    before = path.read_bytes()

    with pytest.raises(ValueError, match="invalid registry.*chain broken at record 1.*fresh registry path"):
        registry.append("must-not-append")

    assert path.read_bytes() == before


@pytest.mark.parametrize("field", ["seq", "hash", "prev"])
def test_append_rejects_reserved_chain_fields(tmp_path, field):
    registry = Registry(tmp_path / "registry.jsonl")
    with pytest.raises(ValueError, match="reserved"):
        registry.append("bad", **{field: "override"})


def test_append_reports_malformed_json_without_modifying_it(tmp_path):
    path = tmp_path / "registry.jsonl"
    path.write_text('{"seq": 0}\nnot-json\n')
    before = path.read_bytes()
    with pytest.raises(ValueError, match="malformed registry.*line 2.*fresh registry path"):
        Registry(path).append("new")
    assert path.read_bytes() == before
