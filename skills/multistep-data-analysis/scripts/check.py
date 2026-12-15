"""Reproduce the synthetic recovery and invalidation checks from the skill root."""
import json
import sqlite3
import uuid
import tempfile
import time
from pathlib import Path
from shutil import copytree
from unittest.mock import patch
from statistics import median
import run as runner


def verify(root):
    inp = copytree(Path(__file__).resolve().parents[1] / "examples", root / "input")
    out, work = root / "output", root / "work"
    data, plan = inp / "readings.txt", inp / "plan.json"
    original = data.read_text()
    p = runner.read(plan)
    events = []

    def call(name, status="complete", fresh=False):
        start = time.perf_counter()
        actual = runner.run(inp, plan, work, out, fresh)
        elapsed = time.perf_counter() - start
        r = runner.read(out / "result.json")
        assert r["status"] == actual == status, r
        assert set(runner.read(inp / "case.json")["output_contract"]) <= set(r)
        for n, h in r["artifacts"].items():
            assert runner.digest(out / n) == h
        for n in sum(runner.STAGES.values(), []):
            assert (out / n).exists() == (n in r["artifacts"])
        events.append(dict(name=name, seconds=elapsed, status=status, input=r["sources"],
                           steps={k:v["status"] for k,v in r["steps"].items()}))
        return r

    def oracle(r):
        assert r["changes"]["after"] == 5
        a, b = r["summary"]
        assert a["rows"] == [1,3] and b["rows"] == [2,6,9]
        assert a["sd"] == 8**.5 and b["sd"] == 10
        assert runner.read(out / "points.json") == [["A",2,10,14,12,12],["B",3,0,20,10,10]]
        report = (out / "report.md").read_text(encoding="utf-8")
        assert "| A | 2 | 10.0 | 14.0 | 12.0 | 12.0 |" in report
        assert "| B | 3 | 0.0 | 20.0 | 10.0 | 10.0 |" in report
        assert (out / "chart.png").read_bytes().startswith(b"\x89PNG")

    oracle(call("warmup"))
    times = {"fresh": [], "resume": []}
    for i in range(6):
        for arm in (list(times) if i%2 == 0 else list(reversed(times))):
            with patch.object(runner, "plot", side_effect=PermissionError("synthetic")):
                failed = call("interrupt", "partial", True)
                assert failed["chart"] is None and failed["report"] is None and failed["summary"]
            oracle(call(arm, fresh=arm=="fresh"))
            event = events[-1]
            assert list(event["steps"].values()).count("computed") == (5 if arm=="fresh" else 2)
            times[arm].append(event["seconds"])
    oracle(call("repeat"))
    assert set(events[-1]["steps"].values()) == {"reused"}
    (out / "stats.json").write_text("[]")
    oracle(call("corrupt"))
    assert list(events[-1]["steps"].values()) == ["reused"]*2 + ["computed"]*3
    (out / "chart.png").unlink()
    oracle(call("lost_png"))
    assert events[-1]["steps"]["plot"] == "computed"
    quality = []
    for value in (16, 18, 24, 30):
        data.write_text(original.replace("14", str(value)))
        naive = runner.read(out / "stats.json")[0]["mean"]
        expected = (10 + value)/2
        updated = call("edited")["summary"][0]["mean"]
        assert updated == expected and naive != expected
        quality.append(dict(expected=expected, file_exists_cache=naive, verified=updated))
    runner.write(plan, dict(p, version="2", duplicates="keep"))
    assert call("rule_change")["changes"]["after"] == 6
    assert set(events[-1]["steps"].values()) == {"computed"}
    runner.write(plan, dict(p, value="absent"))
    assert call("missing_column","partial")["summary"] is None
    runner.write(plan, p)
    data.write_text("batch,sec\n")
    call("empty","partial")
    data.write_bytes(b"\xff\xfe")
    call("encoding","failed")
    data.write_text("batch,sec\nA,0\nA,nan\n")
    assert call("singleton")["summary"][0]["sd"] is None
    data.unlink()
    call("missing_file","failed")
    db = inp / "lab.db"
    conn = sqlite3.connect(db)
    conn.execute("create table samples(id integer primary key, temp real)")
    conn.executemany("insert into samples(temp) values (?)", [(i,) for i in range(1200)])
    conn.commit()
    conn.close()
    sql = "SELECT id, temp FROM samples ORDER BY id"
    spec = dict(p, source=db.name, sql=sql, value="temp", group=None, unit="K",
                bounds=[0,None], basis="Synthetic temperature series", question="Mean temperature?")
    runner.write(plan, spec)
    db_result = call("sqlite")
    assert db_result["summary"][0]["mean"] == 599.5 and db_result["changes"]["after"] == 1200
    runner.write(plan, dict(spec, sql="SELECT bad FROM samples"))
    call("bad_sql","failed")
    db.write_bytes(b"broken")
    call("bad_db","failed")
    runner.write(inp / "series.json", [{"batch":"a","sec":x} for x in [1,2,3,4,100]])
    runner.write(plan, dict(p, source="series.json"))
    case = runner.read(inp / "case.json")
    case["output_contract"].append("unknown")
    runner.write(inp / "case.json", case)
    r = call("unmapped_json","partial")
    assert r["unresolved"] == ["unknown"] and r["summary"][0]["flagged"] == [5]
    return dict(versions=r["versions"], checks=len(events), quality=quality,
                median_seconds={k:median(v) for k,v in times.items()}, events=events)


if __name__ == "__main__":
    summary = verify(Path(tempfile.gettempdir()) / ("lab-" + uuid.uuid4().hex))
    print(json.dumps(summary, indent=2))
