"""The extension's table agent: file + question -> protected answer (local-service/data_qa.py).

The LLM is a MockLLM: the tests check what it is sent, what comes back, and that every failure is
a code and never a value."""
import os
import sys
from types import SimpleNamespace as S

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("local-service", "engine-data", "privacy-engine"):
    sys.path.insert(0, os.path.join(ROOT, sub))

pytest.importorskip("pandas")
import data_qa  # noqa: E402
from govshield_data import LLMError, MockLLM  # noqa: E402

PHONE = "01012345678"


def fake_detect(text):
    out = []
    i = text.find(PHONE)
    while i >= 0:
        out.append(S(type="PHONE", start=i, end=i + len(PHONE), value=PHONE))
        i = text.find(PHONE, i + 1)
    return out


def _csv(rows=24):
    lines = ["department,salary,city"]
    for i in range(rows):
        lines.append(f"{'IT' if i % 2 else 'HR'},{7345 + i * 13},{'Cairo' if i % 3 else 'Giza'}")
    return "\n".join(lines).encode("utf-8")


PLAN = {"version": 1, "group_by": ["col_1"], "metrics": [{"op": "avg", "column": "col_2", "as": "avg_salary"}]}


@pytest.fixture(autouse=True)
def _fresh():
    data_qa.reset_guards()


def test_answer_is_computed_locally_and_llm_sees_no_values():
    llm = MockLLM([PLAN])
    out = data_qa.ask_table(_csv(), "t.csv", "average salary per department", "en", provider=llm, detect=fake_detect)
    assert out["status"] == "ok", out
    assert out["columns"][0] == "department" and "avg_salary" in out["columns"]
    assert len(out["rows"]) == 2
    sent = llm.everything_sent
    assert "7345" not in sent and "Cairo" not in sent and "Giza" not in sent


def test_question_with_a_phone_is_masked_before_the_llm():
    llm = MockLLM([PLAN])
    out = data_qa.ask_table(_csv(), "t.csv", f"average salary, call {PHONE}", "en", provider=llm, detect=fake_detect)
    assert out["status"] == "ok", out
    assert PHONE not in llm.everything_sent
    assert PHONE not in out["question_sent"]


def test_no_key_means_no_call(monkeypatch, tmp_path):
    monkeypatch.delenv("GOVSHIELD_LLM_API_KEY", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    out = data_qa.ask_table(_csv(), "t.csv", "average salary", "en", detect=fake_detect)
    assert out == {"status": "error", "code": "NO_API_KEY",
                   "message": "The AI key is not set up on this computer."}


def test_key_comes_from_llm_env_file_and_is_never_returned(monkeypatch, tmp_path):
    monkeypatch.delenv("GOVSHIELD_LLM_API_KEY", raising=False)
    monkeypatch.delenv("GOVSHIELD_LLM_MODEL", raising=False)
    (tmp_path / "GovShield").mkdir()
    (tmp_path / "GovShield" / "llm.env").write_text("GOVSHIELD_LLM_API_KEY=sk-test-123\n", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    key, model = data_qa.llm_settings()
    assert key == "sk-test-123" and model == data_qa.DEFAULT_MODEL
    assert "sk-test-123" not in repr(data_qa.make_provider())


def test_file_with_a_secret_is_refused_before_the_llm(monkeypatch):
    import secrets_check
    monkeypatch.setattr(secrets_check, "safe_detect",
                        lambda s: [S(type="SECRET")] if "sk-live-" in s else [])
    raw = b"user,note\nann,sk-live-abcdef123456\nbob,fine\n"
    llm = MockLLM([PLAN])
    out = data_qa.ask_table(raw, "t.csv", "how many users", "en", provider=llm, detect=fake_detect)
    assert out["status"] == "error" and out["code"] == "SECRET_IN_FILE"
    assert llm.calls == []


def test_llm_failure_is_a_code_only():
    llm = MockLLM([LLMError("RATE_LIMITED")])
    out = data_qa.ask_table(_csv(), "t.csv", "average salary", "en", provider=llm, detect=fake_detect)
    assert out["status"] == "error" and out["code"] == "LLM" and out["detail"] == "RATE_LIMITED"


def test_declined_question():
    out = data_qa.ask_table(_csv(), "t.csv", "write me a poem", "en",
                            provider=MockLLM([{"cannot_answer": True}]), detect=fake_detect)
    assert out["code"] == "DECLINED"


def test_bad_plan_from_the_llm_is_rejected():
    bad = {"version": 1, "group_by": ["col_9"], "metrics": [{"op": "avg", "column": "col_2", "as": "x"}]}
    out = data_qa.ask_table(_csv(), "t.csv", "average salary", "en", provider=MockLLM([bad]), detect=fake_detect)
    assert out["code"] == "PLAN_REJECTED"


def test_small_groups_are_hidden_by_the_output_guard():
    raw = _csv(24) + b"\nRARE,5000,Cairo\n"
    out = data_qa.ask_table(raw, "t.csv", "average salary per department", "en",
                            provider=MockLLM([PLAN]), detect=fake_detect)
    assert out["status"] == "ok"
    assert all(r[0] != "RARE" for r in out["rows"])
    assert out["notices"], "the person is told that a group was hidden"


def test_garbage_file_is_an_error_not_a_crash():
    out = data_qa.ask_table(b"\x00\x01\x02", "t.xlsx", "average salary", "en", provider=MockLLM([PLAN]), detect=fake_detect)
    assert out["status"] == "error"


def test_saved_key_is_used_and_bad_shapes_are_refused(monkeypatch, tmp_path):
    monkeypatch.delenv("GOVSHIELD_LLM_API_KEY", raising=False)
    monkeypatch.delenv("GOVSHIELD_LLM_MODEL", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    for bad in ("short", "has space in it 1234567890", "x" * 301, "key;rm -rf 12345678901234"):
        with pytest.raises(ValueError):
            data_qa.save_llm_key(bad)
    good = "sk-ant-api03-" + "a" * 30
    data_qa.save_llm_key(good, "claude-sonnet-5-5")
    assert data_qa.llm_settings() == (good, "claude-sonnet-5-5")
    assert (tmp_path / "GovShield" / "llm.env").read_text(encoding="utf-8").count("\n") == 2
    monkeypatch.delenv("GOVSHIELD_LLM_API_KEY", raising=False)     # a new process reads the file
    assert data_qa.llm_settings()[0] == good


def test_groq_key_is_recognised_and_the_provider_is_chosen(monkeypatch, tmp_path):
    for k in ("GOVSHIELD_LLM_API_KEY", "GOVSHIELD_LLM_MODEL", "GOVSHIELD_LLM_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    key = "gsk_" + "a" * 40
    data_qa.save_llm_key(key)                                   # no provider given: gsk_ means Groq
    assert data_qa.llm_provider() == "groq"
    assert data_qa.llm_settings() == (key, data_qa.DEFAULT_MODELS["groq"])
    from govshield_data import OpenAICompatProvider
    assert isinstance(data_qa.make_provider()._inner, OpenAICompatProvider)
    assert key not in repr(data_qa.make_provider())
    other = "sk-ant-api03-" + "b" * 30
    data_qa.save_llm_key(other, provider="anthropic")
    assert data_qa.llm_provider() == "anthropic" and data_qa.llm_settings()[1] == data_qa.DEFAULT_MODEL
    data_qa.save_llm_key(other)                                 # the older provider choice is dropped
    assert "GOVSHIELD_LLM_PROVIDER" not in os.environ
    with pytest.raises(ValueError):
        data_qa.save_llm_key(key, provider="somebody-else")

TABLE_PLAN = {"version": 1, "kind": "table",
              "derive": [{"name": "salary_plus_20", "op": "pct_up", "column": "col_2", "value": 20}]}


def test_table_plan_returns_a_csv_with_the_new_column_and_llm_sees_no_values():
    import base64
    llm = MockLLM([TABLE_PLAN])
    out = data_qa.ask_table(_csv(), "t.csv", "raise salaries by 20 percent", "en", provider=llm, detect=fake_detect)
    assert out["status"] == "ok" and out["kind"] == "table", out
    csv = base64.b64decode(out["csv_b64"]).decode("utf-8-sig").splitlines()
    assert csv[0] == "department,salary,city,salary_plus_20"
    assert csv[1].endswith(",8814.00") and len(csv) == 25            # 7345 * 1.2, every row kept
    assert out["filename"] == "t_result.csv" and out["rows_out"] == 24
    assert out["columns"] == ["salary_plus_20"] and len(out["preview"]) == 5
    assert any("salary_plus_20" in line for line in out["plan"])
    sent = llm.everything_sent
    assert "7345" not in sent and "Cairo" not in sent


def test_table_plan_on_a_non_numeric_column_is_rejected():
    llm = MockLLM([{"version": 1, "kind": "table",
                    "derive": [{"name": "x", "op": "mul", "column": "col_1", "value": 2}]}] * 3)
    out = data_qa.ask_table(_csv(), "t.csv", "double the department", "en", provider=llm, detect=fake_detect)
    assert out["status"] == "error" and out["code"] == "PLAN_REJECTED" and "TYPE_MISMATCH" in out["detail"]


DASH = {"version": 1, "kind": "dashboard", "panels": [
    {"chart": "kpi", "metrics": [{"op": "avg", "column": "col_2", "as": "avg_salary"}]},
    {"chart": "bar", "group_by": ["col_1"], "metrics": [{"op": "avg", "column": "col_2", "as": "avg_salary"}]},
    {"chart": "pie", "group_by": ["col_3"], "metrics": [{"op": "count", "as": "n"}]}]}


def test_dashboard_returns_protected_panels_and_llm_sees_no_values():
    llm = MockLLM([DASH])
    out = data_qa.ask_table(_csv(), "t.csv", "make me a dashboard", "en", provider=llm, detect=fake_detect)
    assert out["status"] == "ok" and out["kind"] == "dashboard", out
    assert [p["chart"] for p in out["panels"]] == ["kpi", "bar", "pie"]
    assert all(p["rows"] for p in out["panels"]), out["panels"]
    assert out["panels"][1]["columns"][0] == "department" and len(out["panels"][1]["rows"]) == 2
    assert out["panels"][0]["title"] == "avg(salary)"
    sent = llm.everything_sent
    assert "7345" not in sent and "Cairo" not in sent


def test_dashboard_hides_small_groups_per_panel():
    tiny = _csv(rows=6)                       # 3 + 3 rows per department: under the minimum group size
    llm = MockLLM([DASH])
    out = data_qa.ask_table(tiny, "t.csv", "dashboard", "en", provider=llm, detect=fake_detect)
    assert out["status"] == "ok"
    assert out["panels"][1]["rows"] == [] and out["panels"][1]["notices"]


def test_the_exact_llm_request_is_kept_on_this_computer_as_proof(tmp_path):
    import json
    llm = data_qa.AuditedProvider(MockLLM([PLAN]), "groq", "m", data_dir=tmp_path)
    out = data_qa.ask_table(_csv(), "t.csv", f"average salary, call {PHONE}", "en", provider=llm, detect=fake_detect)
    assert out["status"] == "ok", out
    doc = json.loads((tmp_path / "last_llm_request.json").read_text(encoding="utf-8"))
    raw = json.dumps(doc, ensure_ascii=False)
    assert "col_2" in doc["user"] and "plan_schema" in doc
    assert PHONE not in raw and "7345" not in raw and "Cairo" not in raw and "Giza" not in raw
    assert "api" not in " ".join(doc).lower().replace("plan_schema", "")        # no key field at all


def test_last_request_is_what_the_audit_button_shows(tmp_path):
    assert data_qa.last_request(tmp_path) is None
    llm = data_qa.AuditedProvider(MockLLM([PLAN]), "groq", "m1", data_dir=tmp_path)
    data_qa.ask_table(_csv(), "t.csv", "average salary per department", "en", provider=llm, detect=fake_detect)
    got = data_qa.last_request(tmp_path)
    assert got["provider"] == "groq" and got["model"] == "m1"
    assert "average salary per department" in got["user"] and "7345" not in got["user"]
    assert set(got) == {"time", "provider", "model", "system", "user"}                 # no schema blob, no key


def test_lower_min_group_shows_a_small_result_and_default_still_hides_it():
    tiny = b"dept,budget\nA,100\nB,250\n"
    plan = {"version": 1, "metrics": [{"op": "sum", "column": "col_2", "as": "total"}]}
    hidden = data_qa.ask_table(tiny, "b.csv", "total budget", "en", provider=MockLLM([plan]), detect=fake_detect)
    assert hidden["status"] == "ok" and hidden["rows"] == []
    data_qa.reset_guards()
    shown = data_qa.ask_table(tiny, "b.csv", "total budget", "en", provider=MockLLM([plan]), detect=fake_detect, min_group=2)
    assert shown["status"] == "ok" and shown["rows"] and "350" in str(shown["rows"][0])
    assert data_qa._clamp_group(1) == 2 and data_qa._clamp_group("x") == 5 and data_qa._clamp_group(999) == 50


def _advanced_llm(code):
    def respond(system, user, schema):
        return {"steps": ["group"]} if system.startswith("You plan") else {"code": code}
    return MockLLM(respond)


def test_advanced_mode_runs_model_code_locally():
    import base64
    llm = _advanced_llm("result = df.groupby('col_1')['col_2'].mean().reset_index()")
    out = data_qa.ask_advanced(_csv(), "t.csv", "average salary per department", "en", provider=llm, detect=fake_detect)
    assert out["status"] == "ok" and out["kind"] == "code" and len(out["rows"]) == 2, out
    assert "groupby" in out["code"] and out["plan"] == ["group"]
    assert b"HR" in base64.b64decode(out["csv_b64"])
    assert "7345" not in str(llm.calls)                                     # no value reached the model


def test_advanced_mode_merges_a_second_file():
    llm = _advanced_llm("m = df.merge(df2, left_on='col_1', right_on='t2_col_1', how='left')\n"
                        "result = m.groupby('t2_col_2')['col_2'].mean().reset_index()")
    second = "department,boss\nHR,Amal\nIT,Omar\n".encode("utf-8")
    out = data_qa.ask_advanced(_csv(), "t.csv", "average salary per boss", "en", provider=llm, detect=fake_detect,
                               extras=[(second, "boss.csv")])
    assert out["status"] == "ok" and len(out["rows"]) == 2, out
    assert {r[0] for r in out["rows"]} == {"Amal", "Omar"}
    assert "Amal" not in str(llm.calls) and "7345" not in str(llm.calls)    # no value of either file reached the model


def test_advanced_mode_refuses_dangerous_code_and_reports_a_code_only():
    out = data_qa.ask_advanced(_csv(), "t.csv", "list files", "en",
                               provider=_advanced_llm("import os\nresult = os.listdir('.')"), detect=fake_detect)
    assert out["status"] == "error" and out["code"] == "ADVANCED_FAILED" and out["detail"] == "FORBIDDEN_IMPORT"


def test_advanced_follow_up_gets_the_previous_code_and_charts_come_back():
    import json
    seen = []

    def respond(system, user, schema):
        if system.startswith("You plan"):
            return {"steps": ["x"]}
        seen.append(user)
        return {"code": "result = df.groupby('col_1')['col_2'].mean().reset_index()\nchart = 'bar'"}

    llm = MockLLM(respond)
    first = data_qa.ask_advanced(_csv(), "t.csv", "average salary per department", "en", provider=llm,
                                 detect=fake_detect, session="s1")
    assert first["panels"][0]["chart"] == "bar" and len(first["panels"][0]["rows"]) == 2
    data_qa.ask_advanced(_csv(), "t.csv", "now as a pie", "en", provider=llm, detect=fake_detect, session="s1")
    assert "previous" not in json.loads(seen[0]) and json.loads(seen[1])["previous"][0]["question"] == "average salary per department"
    data_qa.ask_advanced(_csv(), "t.csv", "another file", "en", provider=llm, detect=fake_detect, session="other")
    assert "previous" not in json.loads(seen[2])


def test_inspect_table_flags_sensitive_tables_without_returning_values():
    sensitive = "name,phone,salary\nAhmed Ali,01012345678,5000\nMona Said,01198765432,6000\n".encode()
    plain = "dept,salary\nA,100\nB,200\nC,300\n".encode()
    out = data_qa.inspect_table(sensitive, "s.csv", detect=lambda t: [{"type": "PHONE"}] if "010" in t or "011" in t else [])
    assert out["sensitive"] is True and out["flagged_columns"] >= 1 and "01012345678" not in str(out)
    out = data_qa.inspect_table(plain, "p.csv", detect=lambda t: [])
    assert out["sensitive"] is False and out["rows"] == 3 and out["columns"] == 2
    broken = data_qa.inspect_table(b"\x00\x01 not a table", "x.xlsx", detect=lambda t: [])
    assert broken["sensitive"] is True                                  # cannot tell: closed-fail
