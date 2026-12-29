"""Questions on a table for the extension (Phase 2 agent): file + question -> protected answer.

One call does what the Streamlit tab does in four steps (table_qa.py):
  load -> secrets check -> column kinds -> question gate -> LLM plan -> plan validation
  -> differencing guard -> local run -> output guard.

What leaves the machine (only to the LLM): column aliases, kinds, safe labels and the question after
detect(). Rows never leave. The answer returned here is already through the output guard.

The LLM is Groq (free plan, OpenAI-style API) or Anthropic. Settings come from the environment
(GOVSHIELD_LLM_API_KEY, GOVSHIELD_LLM_MODEL, GOVSHIELD_LLM_PROVIDER) or from llm.env in the GovShield
data folder (%LOCALAPPDATA%\\GovShield). A key that starts with gsk_ is taken as Groq. The key is never
logged or returned.
"""
from __future__ import annotations

import hashlib
import os
import sys
import threading
from collections import OrderedDict
from pathlib import Path

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (BASE, os.path.join(BASE, "engine-data")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DEFAULT_MODEL = "claude-sonnet-5-5"          # Anthropic
DEFAULT_MODELS = {"anthropic": DEFAULT_MODEL, "groq": "openai/gpt-oss-120b"}
GROQ_BASE = "https://api.groq.com/openai/v1"
PROVIDERS = ("groq", "anthropic")
MAX_GUARDS = 50
MAX_SESSIONS = 20
MAX_TURNS = 4
_SESSIONS: "OrderedDict[str, list]" = OrderedDict()
_GUARDS: "OrderedDict[str, object]" = OrderedDict()
_LOCK = threading.Lock()


# ------------------------------------------------------------------ LLM settings

def _data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "GovShield"


def _read_env_file(path: Path) -> dict:
    out = {}
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def _settings_file(data_dir: Path | None) -> dict:
    return _read_env_file((data_dir or _data_dir()) / "llm.env")


def llm_provider(data_dir: Path | None = None) -> str:
    f = _settings_file(data_dir)
    key = os.environ.get("GOVSHIELD_LLM_API_KEY") or f.get("GOVSHIELD_LLM_API_KEY", "")
    named = (os.environ.get("GOVSHIELD_LLM_PROVIDER") or f.get("GOVSHIELD_LLM_PROVIDER", "")).lower()
    if named in PROVIDERS:
        return named
    return "groq" if key.startswith("gsk_") else "anthropic"


def llm_settings(data_dir: Path | None = None) -> tuple[str, str]:
    """-> (api_key, model). Empty key means the agent is not set up."""
    f = _settings_file(data_dir)
    key = os.environ.get("GOVSHIELD_LLM_API_KEY") or f.get("GOVSHIELD_LLM_API_KEY", "")
    model = (os.environ.get("GOVSHIELD_LLM_MODEL") or f.get("GOVSHIELD_LLM_MODEL", "")
             or DEFAULT_MODELS[llm_provider(data_dir)])
    return key, model


def save_llm_key(api_key: str, model: str = "", data_dir: Path | None = None, provider: str = "") -> None:
    """Keep the key for this computer (llm.env in the GovShield data folder) and use it right away.
    Raises ValueError("BAD_KEY_SHAPE") for anything that does not look like an API key."""
    import re
    key, model, provider = (api_key or "").strip(), (model or "").strip(), (provider or "").strip().lower()
    if provider and provider not in PROVIDERS:
        raise ValueError("BAD_KEY_SHAPE")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,300}", key) or (model and not re.fullmatch(r"[A-Za-z0-9._\-]{3,80}", model)):
        raise ValueError("BAD_KEY_SHAPE")
    folder = data_dir or _data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    lines = ([f"GOVSHIELD_LLM_API_KEY={key}"] + ([f"GOVSHIELD_LLM_MODEL={model}"] if model else [])
             + ([f"GOVSHIELD_LLM_PROVIDER={provider}"] if provider else []))
    (folder / "llm.env").write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ["GOVSHIELD_LLM_API_KEY"] = key
    for name, value in (("GOVSHIELD_LLM_MODEL", model), ("GOVSHIELD_LLM_PROVIDER", provider)):
        if value:
            os.environ[name] = value
        else:
            os.environ.pop(name, None)          # an older choice must not outlive the new key


def llm_configured() -> bool:
    return bool(llm_settings()[0])


class AuditedProvider:
    """Wraps the real provider and keeps, on this computer only, EXACTLY the text handed to the LLM in its
    last call (system prompt, user message, plan schema), in last_llm_request.json in the data folder.
    This is the proof of what left the machine: open it and search it for any value. No key is in it."""

    def __init__(self, inner, name: str, model: str, data_dir: Path | None = None):
        self._inner, self._name, self._model, self._dir = inner, name, model, data_dir
        self._calls: list[tuple[str, str]] = []

    def __repr__(self) -> str:
        return f"AuditedProvider({self._name}, {self._model})"

    def complete(self, system: str, user: str, schema: dict) -> dict:
        import json
        import time
        try:
            folder = self._dir or _data_dir()
            folder.mkdir(parents=True, exist_ok=True)
            self._calls.append((system, user))
            n = len(self._calls)
            doc = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "provider": self._name, "model": self._model,
                   "system": system if n == 1 else "\n\n=====\n\n".join(dict.fromkeys(c[0] for c in self._calls)),
                   "user": user if n == 1 else "\n\n".join("--- call %d ---\n%s" % (i, u) for i, (_, u) in enumerate(self._calls, 1)),
                   "plan_schema": schema}
            tmp = folder / "last_llm_request.json.tmp"
            tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(folder / "last_llm_request.json")
        except OSError:
            pass                                    # a failed note must not change what is sent
        return self._inner.complete(system, user, schema)


def last_request(data_dir: Path | None = None) -> dict | None:
    """What the LLM was sent in the last call (for the "what did the model see" button), or None."""
    import json
    try:
        doc = json.loads(((data_dir or _data_dir()) / "last_llm_request.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    return {k: str(doc.get(k, "")) for k in ("time", "provider", "model", "system", "user")}


def make_provider():
    from govshield_data import AnthropicProvider, OpenAICompatProvider
    key, model = llm_settings()
    if llm_provider() == "groq":
        return AuditedProvider(OpenAICompatProvider(api_key=key, model=model, base_url=GROQ_BASE), "groq", model)
    return AuditedProvider(AnthropicProvider(api_key=key, model=model), "anthropic", model)   # raises LLMConfigError without a key


# ------------------------------------------------------------------ errors (codes and short texts only)

_MESSAGES = {
    "NO_API_KEY": ("مفتاح الذكاء الاصطناعي غير مضبوط على هذا الجهاز.", "The AI key is not set up on this computer."),
    "SECRET_IN_FILE": ("الملف فيه سر (كلمة مرور أو مفتاح)، تم منعه بالكامل.", "The file contains a secret (password or key) and was blocked."),
    "TABLE": ("تعذّر قراءة الجدول.", "The table could not be read."),
    "QUESTION_BLOCKED": ("السؤال فيه بيانات لا يمكن إرسالها.", "The question contains data that cannot be sent."),
    "DECLINED": ("لا يمكن الإجابة على هذا السؤال بالعمليات المتاحة.", "This question cannot be answered with the available operations."),
    "PLAN_REJECTED": ("الخطة المقترحة غير مسموحة وتم رفضها.", "The proposed plan is not allowed and was rejected."),
    "DIFFERENCING": ("تم منع السؤال لأنه مع أسئلة سابقة قد يكشف مجموعة صغيرة.", "Blocked: together with earlier questions it could reveal a small group."),
    "TOO_MANY_QUERIES": ("وصلت للحد الأقصى من الأسئلة في هذه الجلسة.", "You reached the question limit for this session."),
    "ADVANCED_FAILED": ("الوضع المتقدم ماقدرش يطلّع كود شغّال بعد كذا محاولة.", "Advanced mode could not produce working code after several attempts."),
    "LLM": ("تعذّر الاتصال بخدمة الذكاء الاصطناعي.", "The AI service could not be reached."),
    "ERROR": ("حدث خطأ، تم إيقاف العملية.", "An error occurred; the request was stopped."),
}


def _error(code: str, lang: str, detail: str = "") -> dict:
    ar, en = _MESSAGES.get(code, _MESSAGES["ERROR"])
    out = {"status": "error", "code": code, "message": ar if lang == "ar" else en}
    if detail:
        out["detail"] = detail          # a code or a type name, never a value
    return out


def _classify_error(exc: Exception, lang: str) -> dict:
    from govshield_data import (LLMConfigError, LLMError, PlanDeclined, PlanRejected, QuestionBlocked)
    from govshield_data.table_load import TableLoadError
    from classifier_adapter import SecretInTable
    from differencing import DifferencingBlocked
    if isinstance(exc, SecretInTable):
        return _error("SECRET_IN_FILE", lang)
    if isinstance(exc, DifferencingBlocked):
        return _error("TOO_MANY_QUERIES" if exc.code == "TOO_MANY_QUERIES" else "DIFFERENCING", lang)
    if isinstance(exc, QuestionBlocked):
        return _error("QUESTION_BLOCKED", lang, exc.code)
    if type(exc).__name__ == "AdvancedFailed":
        return _error("ADVANCED_FAILED", lang, exc.code)
    if isinstance(exc, PlanDeclined):
        return _error("DECLINED", lang)
    if isinstance(exc, PlanRejected):
        codes = ", ".join(sorted({i.code for i in getattr(exc, "issues", [])})) or "INVALID_PLAN"
        return _error("PLAN_REJECTED", lang, codes)
    if isinstance(exc, LLMConfigError):
        return _error("NO_API_KEY", lang)
    if isinstance(exc, LLMError):
        return _error("LLM", lang, exc.code)
    if isinstance(exc, TableLoadError):
        return _error("TABLE", lang, str(exc))
    return _error("ERROR", lang, type(exc).__name__)


# ------------------------------------------------------------------ the call

def _clamp_group(n) -> int:
    """The smallest group the user allows to be shown: 5 by default, never below 2 (the engine floor)."""
    try:
        return max(2, min(50, int(n)))
    except (TypeError, ValueError):
        return 5


def _guard_for(df, min_group: int = 5):
    from differencing import DifferencingGuard
    from govshield_data import OutputPolicy
    digest = hashlib.sha256(df.to_csv(index=False).encode("utf-8")).hexdigest() + ":%d" % min_group
    with _LOCK:
        g = _GUARDS.get(digest)
        if g is None:
            g = DifferencingGuard(min_group=min_group)
            _GUARDS[digest] = g
            while len(_GUARDS) > MAX_GUARDS:
                _GUARDS.popitem(last=False)
        else:
            _GUARDS.move_to_end(digest)
        return g


def reset_guards() -> None:
    with _LOCK:
        _GUARDS.clear()
        _SESSIONS.clear()


def _col(schema, alias: str) -> str:
    spec = schema.get(alias)
    return spec.real_name if spec else alias


def describe_plan(plan, schema, lang: str) -> list[str]:
    """The plan in words, with real column names. For the person's own screen only."""
    ar = lang == "ar"
    lines = []
    for i, p in enumerate(plan.panels):
        lines.append(f"{'رسم' if ar else 'Chart'} {i + 1}: " + _panel_title(p, schema, ar) + f" [{p.chart}]")
    for f in plan.filters:
        op = getattr(f.op, "value", f.op)
        val = f.value if f.value is not None else ", ".join(map(str, f.values or []))
        lines.append(f"{'فلتر' if ar else 'Filter'}: {_col(schema, f.column)} {op} {val}".strip())
    _ops = {"mul": "×", "add": "+", "sub": "−", "div": "÷"}
    for d in plan.derive:
        what = _col(schema, d.column)
        if d.op in ("pct_up", "pct_down"):
            how = f"{'+' if d.op == 'pct_up' else '−'}{d.value}%"
        else:
            how = f"{_ops[d.op]} {d.value if d.value is not None else _col(schema, d.other)}"
        lines.append(f"{'عمود جديد' if ar else 'New column'}: {d.name} = {what} {how}")
    if plan.group_by:
        lines.append(f"{'تجميع حسب' if ar else 'Group by'}: " + ", ".join(_col(schema, a) for a in plan.group_by))
    for m in plan.metrics:
        what = _col(schema, m.column) if m.column else ("الصفوف" if ar else "rows")
        lines.append(f"{'حساب' if ar else 'Compute'}: {getattr(m.op, 'value', m.op)}({what}) → {m.name}")
    for o in plan.order_by:
        by = _col(schema, o.by) if schema.get(o.by) else o.by
        lines.append(f"{'ترتيب' if ar else 'Order'}: {by} {getattr(o.direction, 'value', o.direction)}")
    if plan.limit:
        lines.append(f"{'حد أقصى' if ar else 'Limit'}: {plan.limit}")
    return lines


def _panel_title(p, schema, ar: bool) -> str:
    """Built locally from the plan (real column names, for the person's own screen), never from LLM text."""
    m = p.metrics[0]
    what = _col(schema, m.column) if m.column else ("الصفوف" if ar else "rows")
    title = f"{getattr(m.op, 'value', m.op)}({what})"
    if p.group_by:
        title += f" {'حسب' if ar else 'by'} {_col(schema, p.group_by[0])}"
    return title


def _dashboard_answer(planned, schema, df, table, lang: str, detect, min_group: int = 5) -> dict:
    """kind "dashboard": every panel is an ordinary aggregate, so each one is checked by the differencing
    guard and cut by the output guard exactly like a single answer. A panel that is refused or hidden
    shows its notice and nothing else; the other panels still draw."""
    from govshield_data import OutputPolicy, run_protected
    from differencing import DifferencingBlocked
    ar = lang == "ar"
    policy = OutputPolicy(min_group_size=min_group, lang=lang, label_is_sensitive=lambda s: bool(detect(s)))
    guard = _guard_for(df, min_group)
    panels = []
    for i, p in enumerate(planned.plan.panels):
        item = {"chart": p.chart, "title": _panel_title(p, schema, ar), "columns": [], "rows": [], "notices": []}
        sub = planned.plan.panel_plan(i)
        try:
            guard.check_and_record(sub, schema, df)
            data = run_protected(sub, schema, df, policy).to_jsonable()
            item["columns"] = [_col(schema, c["name"]) if c["role"] == "group" else c["name"] for c in data["columns"]]
            item["rows"] = data["rows"]
            item["notices"] = [n["text"] for n in data["notices"]]
        except DifferencingBlocked as e:
            item["notices"] = [_MESSAGES["TOO_MANY_QUERIES" if e.code == "TOO_MANY_QUERIES" else "DIFFERENCING"][0 if ar else 1]]
        panels.append(item)
    return {
        "status": "ok",
        "kind": "dashboard",
        "plan": describe_plan(planned.plan, schema, lang),
        "panels": panels,
        "notices": [],
        "question_sent": planned.gated.text,
        "unsure_columns": [],
        "table": {"rows": int(table.n_rows), "columns": int(table.n_cols)},
    }


def _table_answer(planned, schema, df, table, filename: str, lang: str) -> dict:
    """kind "table": the table with the new columns as a CSV for the person's own disk. The LLM never sees it."""
    import base64
    import re as _re
    from govshield_data.executor import execute_table
    out, warns = execute_table(planned.plan, schema, df)
    names = [d.name for d in planned.plan.derive]
    csv = out.to_csv(index=False).encode("utf-8-sig")             # BOM: Excel opens Arabic correctly
    stem = _re.sub(r"[^\w\-]+", "_", (filename or "table").rsplit(".", 1)[0], flags=_re.UNICODE).strip("_") or "table"
    ar = lang == "ar"
    notices = [("الملف الناتج فيه كل الصفوف المطابقة، وبيتحفظ على جهازك بس." if ar
                else "The result file holds every matching row and stays on your computer.")]
    for w in warns:
        if w.code == "division_by_zero":
            notices.append(("قسمة على صفر في %d صف: الخلية اتساب فاضية." if ar else "Division by zero in %d rows: left empty.") % w.count)
        elif w.code == "truncated":
            notices.append(("اتقطع %d صف من النتيجة بسبب الحد الأقصى." if ar else "%d rows were cut by the size limit.") % w.count)
        elif w.code == "unparseable_cells":
            notices.append(("%d خلية مش رقم واتسابت فاضية." if ar else "%d cells were not numbers and were left empty.") % w.count)
    return {
        "status": "ok",
        "kind": "table",
        "plan": describe_plan(planned.plan, schema, lang),
        "notices": notices,
        "columns": names,
        "preview": out[names].head(5).where(out[names].head(5).notna(), "").values.tolist(),
        "rows_out": int(len(out)),
        "csv_b64": base64.b64encode(csv).decode("ascii"),
        "filename": stem + "_result.csv",
        "question_sent": planned.gated.text,
        "unsure_columns": [],
        "table": {"rows": int(table.n_rows), "columns": int(table.n_cols)},
    }


def _turns(session: str) -> list:
    if not session:
        return []
    with _LOCK:
        return list(_SESSIONS.get(session, []))


def _remember(session: str, turn: dict) -> None:
    if not session:
        return
    with _LOCK:
        _SESSIONS.setdefault(session, []).append(turn)
        _SESSIONS[session] = _SESSIONS[session][-MAX_TURNS:]
        _SESSIONS.move_to_end(session)
        while len(_SESSIONS) > MAX_SESSIONS:
            _SESSIONS.popitem(last=False)


def inspect_table(raw: bytes, filename: str, detect=None) -> dict:
    """Is this table sensitive? Used by the chat pages to decide whether to open the assistant for it. Looks at
    column kinds and at a sample of each column with detect(). Answers counts and a flag, never a value.
    If it cannot tell, it says sensitive (closed-fail)."""
    try:
        from govshield_data.table_load import table_load_bytes
        from classifier_adapter import SecretInTable, check_table, hend_classify
        if detect is None:
            from _detect import safe_detect as detect
        table = table_load_bytes(filename or "table.csv", raw)
        df = table.df
        secret = False
        try:
            check_table(df)
        except SecretInTable:
            secret = True
        flagged = 0
        for col in df.columns:
            values = df[col].tolist()
            kind = hend_classify(col, values).value
            cells = [str(v) for v in values[:40] if v is not None and str(v).strip() and str(v) != "nan"]
            hit = kind in ("id", "secret") or bool(cells and detect("\n".join(cells)))
            flagged += 1 if hit else 0
        return {"status": "ok", "sensitive": bool(secret or flagged), "flagged_columns": int(flagged),
                "rows": int(table.n_rows), "columns": int(table.n_cols), "secret": secret}
    except Exception:
        return {"status": "ok", "sensitive": True, "unknown": True}


def ask_advanced(raw: bytes, filename: str, question: str, lang: str = "ar", *, sheet: int = 0,
                 provider=None, detect=None, run=None, session: str = "", extras: list | None = None) -> dict:
    """Advanced mode: the model writes pandas code from aliases and kinds only; it is checked and run here,
    in a separate process. The result stays on this computer (no group-size guard: it is the person's own data
    shown to the person). Any failure is {"status": "error", "code": ...}."""
    import base64
    lang = "ar" if lang == "ar" else "en"
    try:
        from govshield_data import TableSchema, gate_question
        from govshield_data.code_agent import prefixed_schema, run_advanced
        from govshield_data.code_runner import run_code
        from govshield_data.exports import REQUESTABLE, build_files
        from govshield_data.question_gate import GatedQuestion
        from govshield_data.table_load import table_load_bytes
        from classifier_adapter import check_table, hend_classify
        from value_aliases import alias_values
        if detect is None:
            from _detect import safe_detect as detect
        if provider is None:
            provider = make_provider()
        table = table_load_bytes(filename or "table.csv", raw, sheet_index=sheet)
        df = table.df
        check_table(df)
        kinds = [hend_classify(c, df[c].tolist()).value for c in df.columns]
        schema = TableSchema.from_columns(list(zip(df.columns, kinds))).with_safe_labels(detect)
        gated = gate_question(question, detect)
        text, hidden = alias_values(gated.text, df, schema)
        gated = GatedQuestion(text, {**gated.replacements, **hidden})
        other = []                                           # the other tables the person added: df2, df3, df4
        for i, (xraw, xname) in enumerate((extras or [])[:3], start=2):
            xt = table_load_bytes(xname or f"table{i}.csv", xraw)
            check_table(xt.df)
            xkinds = [hend_classify(c, xt.df[c].tolist()).value for c in xt.df.columns]
            xs = prefixed_schema(TableSchema.from_columns(list(zip(xt.df.columns, xkinds))).with_safe_labels(detect), f"t{i}_")
            xtext, xhidden = alias_values(gated.text, xt.df, xs)
            gated = GatedQuestion(xtext, {**gated.replacements, **xhidden})
            other.append((f"df{i}", xs, xt.df))
        prev, merged = [], {}
        for t in _turns(session)[-3:]:                       # earlier turns of this conversation (placeholder form)
            if any(k in gated.replacements and gated.replacements[k] != v for k, v in t["replacements"].items()):
                continue                                     # same placeholder, another value: do not mix them
            prev.append({"question": t["question"], "code": t["code"]})
            merged.update(t["replacements"])
        gated = GatedQuestion(gated.text, {**merged, **gated.replacements})
        res = run_advanced(gated, schema, df, provider, run=run or run_code, history=prev, extras=other)
        _remember(session, {"question": gated.text, "code": res.code, "replacements": dict(gated.replacements)})
        out_cols, out_rows = res.columns, res.rows
        if not out_cols and res.charts:                       # dashboard only: the CSV carries the first chart's data
            out_cols, out_rows = res.charts[0]["columns"], res.charts[0]["rows"]
        csv = "\n".join([",".join('"%s"' % str(x).replace('"', '""') for x in out_cols)] +
                        [",".join('"%s"' % ("" if v is None else str(v).replace('"', '""')) for v in r) for r in out_rows])
        ar = lang == "ar"
        notices = [("الوضع المتقدم: الكود اتنفّذ على جهازك والنتيجة بتظهر عندك بس، من غير حارس الحد الأدنى للصفوف."
                    if ar else "Advanced mode: the code ran on your computer and the result stays here, without the minimum-group guard.")]
        if res.truncated:
            notices.append("اتعرض أول 1000 صف بس." if ar else "Only the first 1000 rows are shown.")
        return {
            "status": "ok", "kind": "code", "plan": res.steps, "notices": notices,
            "columns": res.columns, "rows": res.rows, "code": res.code, "attempts": res.attempts,
            "panels": [{**p, "notices": []} for p in res.charts],
            "csv_b64": base64.b64encode(csv.encode("utf-8-sig")).decode("ascii"), "filename": "advanced_result.csv",
            "files": build_files(res.title, res.columns, res.rows, res.charts, res.report, res.style),
            "style": res.style,
            "output": res.output if res.output in REQUESTABLE else "", "title": res.title, "report": res.report,
            "question_sent": gated.text, "unsure_columns": [],
            "table": {"rows": int(table.n_rows), "columns": int(table.n_cols)},
        }
    except Exception as exc:
        return _classify_error(exc, lang)


def ask_table(raw: bytes, filename: str, question: str, lang: str = "ar", *, sheet: int = 0,
              provider=None, detect=None, min_group: int = 5) -> dict:
    """File bytes + question -> {"status": "ok", ...} or {"status": "error", "code": ...}. Never raises."""
    lang = "ar" if lang == "ar" else "en"
    min_group = _clamp_group(min_group)
    try:
        from govshield_data import OutputPolicy, TableSchema, request_plan, run_protected
        from govshield_data.table_load import table_load_bytes
        from classifier_adapter import check_table, hend_classify, unsure_columns
        from value_aliases import alias_values
        if detect is None:
            from _detect import safe_detect as detect
        if provider is None:
            provider = make_provider()                      # no key: closed-fail before anything else
        table = table_load_bytes(filename or "table.csv", raw, sheet_index=sheet)
        df = table.df
        check_table(df)                                     # a secret anywhere = the whole file is refused
        kinds = [hend_classify(c, df[c].tolist()).value for c in df.columns]
        unsure = unsure_columns(df)
        schema = TableSchema.from_columns(list(zip(df.columns, kinds))).with_safe_labels(detect)
        planned = request_plan(question, schema, provider, detect, n_rows=len(df),
                               mask=lambda text: alias_values(text, df, schema))
        if planned.plan.kind == "table":
            return _table_answer(planned, schema, df, table, filename, lang)
        if planned.plan.kind == "dashboard":
            return _dashboard_answer(planned, schema, df, table, lang, detect, min_group)
        _guard_for(df, min_group).check_and_record(planned.plan, schema, df)
        policy = OutputPolicy(min_group_size=min_group, lang=lang, label_is_sensitive=lambda s: bool(detect(s)))
        protected = run_protected(planned.plan, schema, df, policy)
        data = protected.to_jsonable()
        columns = [_col(schema, c["name"]) if c["role"] == "group" else c["name"] for c in data["columns"]]
        return {
            "status": "ok",
            "columns": columns,
            "rows": data["rows"],
            "notices": [n["text"] for n in data["notices"]],
            "plan": describe_plan(planned.plan, schema, lang),
            "question_sent": planned.gated.text,
            "unsure_columns": [str(c) for c in unsure],
            "table": {"rows": int(table.n_rows), "columns": int(table.n_cols)},
        }
    except Exception as exc:                                # Fail-closed: only a code leaves, never a value
        return _classify_error(exc, lang)
