import json

import pytest
from typer.testing import CliRunner

from mizan.cli import app

runner = CliRunner()


@pytest.fixture
def cfg(example_config):
    return ["--config", str(example_config)]


def invoke(*args):
    return runner.invoke(app, list(args))


def test_version():
    r = invoke("--version")
    assert r.exit_code == 0 and "mizan 0.1.0" in r.output


def test_missing_config_is_a_friendly_error(tmp_path):
    r = invoke("run", "--config", str(tmp_path / "nope.yaml"))
    assert r.exit_code == 2
    assert "Config not found" in r.output and "mizan init" in r.output


def test_full_flow_run_baseline_compare(cfg, tmp_path):
    good = invoke("run", *cfg, "--save-baseline", "--label", "main", "--repeats", "1")
    assert good.exit_code == 0, good.output
    assert "Saved as baseline" in good.output

    same = invoke("compare", *cfg)  # latest vs baseline: the very same run
    assert same.exit_code == 0, same.output

    bad = invoke("run", *cfg, "-p", "variant=cheap_model", "--label", "pr", "--repeats", "1")
    assert bad.exit_code == 0  # running never fails; only the gate does

    failed = invoke("compare", *cfg)
    assert failed.exit_code == 1
    assert "Fail" in failed.output or "FAIL" in failed.output.upper()

    # Machine-readable and PR-comment output
    js = invoke("compare", *cfg, "--format", "json")
    assert js.exit_code == 1
    assert json.loads(js.output)["verdict"] == "fail"

    out = tmp_path / "comment.md"
    md = invoke("compare", *cfg, "--format", "markdown", "--output", str(out))
    assert md.exit_code == 1
    assert out.read_text(encoding="utf-8").startswith("<!-- mizan-comment -->")

    listing = invoke("runs", *cfg)
    assert "main" in listing.output and "pr" in listing.output


def test_strict_turns_warnings_into_failures(cfg):
    invoke("run", *cfg, "--save-baseline", "--repeats", "1", "--suite", "smoke")
    invoke("run", *cfg, "--repeats", "1", "--suite", "smoke", "-p", "variant=loose_tool_desc")
    lenient = invoke("compare", *cfg, "--suite", "smoke", "--format", "json")
    strict = invoke("compare", *cfg, "--suite", "smoke", "--format", "json", "--strict")
    verdict = json.loads(lenient.output)["verdict"]
    assert (lenient.exit_code == 1) == (verdict == "fail")
    assert (strict.exit_code == 1) == (verdict in ("warn", "fail"))


def test_compare_without_baseline_only_checks_absolute_rules(cfg):
    invoke("run", *cfg, "--repeats", "1")
    ok = invoke("compare", *cfg, "--format", "json")
    assert ok.exit_code == 0
    assert any("No baseline" in n for n in json.loads(ok.output)["notes"])
    strict = invoke("compare", *cfg, "--require-baseline")
    assert strict.exit_code == 2 and "No baseline" in strict.output


def test_export_and_import_round_trip(cfg, tmp_path, example_dir):
    invoke("run", *cfg, "--repeats", "1", "--label", "exp")
    out = tmp_path / "run.json"
    assert invoke("export", "latest", *cfg, "-o", str(out)).exit_code == 0
    run_id = json.loads(out.read_text(encoding="utf-8"))["id"]

    other = ["--config", str(example_dir / "mizan.yaml")]
    (example_dir / ".mizan").rename(example_dir / ".mizan_old")  # start from an empty store
    imported = invoke("import", str(out), *other, "--baseline")
    assert imported.exit_code == 0 and run_id in imported.output
    shown = invoke("show", run_id, *other)
    assert shown.exit_code == 0


def test_bad_inputs_exit_with_usage_error(cfg):
    assert invoke("run", *cfg, "-p", "oops").exit_code == 2
    assert invoke("run", *cfg, "-p", "colour=red").exit_code == 2
    assert invoke("run", *cfg, "--suite", "nope").exit_code == 2
    assert invoke("baseline", "run_missing", *cfg).exit_code == 2
    assert invoke("show", "latest", *cfg).exit_code == 2  # empty store


def test_init_scaffolds_a_runnable_project(tmp_path):
    r = invoke("init", str(tmp_path))
    assert r.exit_code == 0
    for f in ("mizan.yaml", "my_agent.py", "datasets/smoke.jsonl", ".github/workflows/mizan.yml"):
        assert (tmp_path / f).exists()
    again = invoke("init", str(tmp_path))
    assert "skip" in again.output
    cfg = ["--config", str(tmp_path / "mizan.yaml")]
    ran = invoke("run", *cfg, "--repeats", "1", "--save-baseline")
    assert ran.exit_code == 0, ran.output
    assert invoke("compare", *cfg).exit_code == 0


def test_serve_offers_a_read_only_switch():
    r = invoke("serve", "--help")
    assert r.exit_code == 0 and "--read-only" in r.output
