import json
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

from dataranger.bench import generate, inject
from dataranger.cli import main
from dataranger.summary import junit


@pytest.fixture
def patrol_args(tmp_path):
    case = inject(generate(7, "small", n_days=40))
    for name, frame in (("facts", case.warehouse["transactions"]),
                        ("refs", case.warehouse["customers"]),
                        ("manifest", case.manifest)):
        frame.to_csv(tmp_path / f"{name}.csv", index=False)
    return ["patrol", "--facts-file", str(tmp_path / "facts.csv"),
            "--ref-file", str(tmp_path / "refs.csv"),
            "--manifest-file", str(tmp_path / "manifest.csv"),
            "--out", str(tmp_path / "report")]


@pytest.mark.parametrize("fail_on_escalate, expected_code", [(False, 0), (True, 2)])
def test_junit_report_lists_escalations_as_failures(patrol_args, tmp_path,
                                                    fail_on_escalate, expected_code):
    report = tmp_path / "reports" / "junit.xml"
    args = patrol_args + ["--junit-out", str(report)]
    if fail_on_escalate:
        args.append("--fail-on-escalate")

    # The report alone never changes the exit code. Only the flag does.
    assert main(args) == expected_code

    root = ET.parse(report).getroot()
    audit = [json.loads(line) for line in (tmp_path / "report" / "audit.jsonl").read_text().splitlines()]
    escalated = sum(r["decision"] == "escalate" for r in audit)
    assert escalated > 0
    assert root.tag == "testsuites"
    assert int(root.get("tests")) == len(audit)
    assert int(root.get("failures")) == escalated
    assert int(root.get("errors")) == 0
    cases = root.findall("./testsuite/testcase")
    assert len(cases) == len(audit)
    failures = [case for case in cases if case.find("failure") is not None]
    assert len(failures) == escalated
    for case in failures:
        assert case.find("failure").get("message").startswith("needs a person: ")


def test_junit_report_for_a_clean_patrol_has_one_passing_case(tmp_path, monkeypatch):
    import dataranger.patrol as patrol_module

    monkeypatch.setattr(patrol_module, "from_files", lambda *args: (None, None, None))
    monkeypatch.setattr(patrol_module, "patrol", lambda *args, **kwargs: SimpleNamespace(incidents=[]))
    monkeypatch.setattr(patrol_module, "write_outputs", lambda *args, **kwargs: None)
    report = tmp_path / "junit.xml"
    args = ["patrol", "--facts-file", "facts.csv", "--ref-file", "refs.csv",
            "--manifest-file", "manifest.csv", "--out", str(tmp_path / "report"),
            "--junit-out", str(report), "--fail-on-escalate"]

    assert main(args) == 0

    root = ET.parse(report).getroot()
    assert root.get("tests") == "1"
    assert root.get("failures") == "0"
    cases = root.findall("./testsuite/testcase")
    assert len(cases) == 1
    assert cases[0].get("name") == "no incidents"
    assert cases[0].find("failure") is None


def test_junit_text_is_escaped_and_decisions_map_to_case_kinds():
    res = SimpleNamespace(incidents=[
        {"partition": '2026-12-01 <&">', "detectors": ["volume <drop> & more"],
         "decision": "escalate", "chosen": {"fix": "reload(day) <&>"}},
        {"partition": "2026-12-02", "detectors": ["duplicate keys"], "decision": "auto-fixed",
         "chosen": {"fix": "dedupe()"}},
        {"partition": "2026-12-03", "detectors": ["late rows"], "decision": "still open",
         "chosen": None},
    ])

    root = ET.fromstring(junit(res, 'payments <&">'))

    assert root.get("tests") == "3"
    assert root.get("failures") == "1"
    assert root.get("skipped") == "1"
    suite = root.find("testsuite")
    assert suite.get("name") == 'payments <&">'
    cases = suite.findall("testcase")
    assert cases[0].get("name") == '2026-12-01 <&">: volume <drop> & more'
    failure = cases[0].find("failure")
    assert failure.get("message") == "needs a person: volume <drop> & more"
    assert "best supported fix: reload(day) <&>" in failure.text
    assert cases[1].find("failure") is None
    assert cases[1].find("skipped") is None
    assert cases[2].find("skipped") is not None


@pytest.mark.parametrize("junit_out", ["folder", "input"])
def test_junit_out_refuses_a_folder_and_an_input_file(patrol_args, tmp_path, junit_out):
    target = tmp_path if junit_out == "folder" else tmp_path / "facts.csv"
    before = (tmp_path / "facts.csv").read_bytes()

    with pytest.raises(SystemExit) as excinfo:
        main(patrol_args + ["--junit-out", str(target)])

    assert excinfo.value.code == 2
    assert (tmp_path / "facts.csv").read_bytes() == before


@pytest.mark.parametrize("clash", ["audit.jsonl", "incidents.csv", "dashboard.html",
                                   "fixed_version.csv", "metadata.csv", "resolutions.jsonl",
                                   "summary"])
def test_junit_out_refuses_patrol_outputs_and_the_summary_file(patrol_args, tmp_path, clash):
    report_dir = tmp_path / "report"
    report_dir.mkdir()
    summary = tmp_path / "summary.md"
    summary.write_text("earlier CI step\n", encoding="utf-8")
    if clash == "summary":
        target = summary
    else:
        target = report_dir / clash
        target.write_text("patrol output\n", encoding="utf-8")
    before = target.read_bytes()

    with pytest.raises(SystemExit) as excinfo:
        main(patrol_args + ["--summary-md", str(summary), "--junit-out", str(target)])

    assert excinfo.value.code == 2
    assert target.read_bytes() == before
    assert summary.read_text(encoding="utf-8") == "earlier CI step\n"
