"""Questions on a table (Phase 2, week 3): the Streamlit tab and the logic behind it.

Flow: upload -> table_load -> column kinds (user can correct) -> question -> plan (LLM, or written by
hand when no API key) -> plan shown for review -> user approves -> local run + output guard -> result
-> safe export.

What leaves the machine: only the column aliases/kinds/safe labels and the question after detect(),
both built by Heba's engine (request_plan). Rows never leave. The real column names are shown on this
screen only, never sent.

The logic functions take plain arguments so tests run without Streamlit.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys

import pandas as pd

# engine-data/ (Hend): مصنّف الأعمدة + فحص الأسرار + حماية الـDifferencing (الفولدر اسمه فيه شرطة فمش بيتعمله import عادي)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine-data"))
from classifier_adapter import SecretInTable, check_table, hend_classify, unsure_columns  # noqa: E402,F401
from value_aliases import alias_values  # noqa: E402
from differencing import DifferencingBlocked, DifferencingGuard  # noqa: E402,F401
from secrets_check import scan_for_secrets  # noqa: E402

from govshield_data import (Agent, ColumnKind, Issue, LLMConfigError, LLMError, OutputPolicy, PlanDeclined,
                            PlanRejected, QuestionBlocked, TableSchema, classify_column,
                            parse_and_validate, request_plan, run_protected)
from govshield_data.planner import PlannedQuery
from govshield_data.question_gate import GatedQuestion, gate_question
from govshield_data.schema_map import BLOCKED_KINDS
from govshield_data.table_load import TableLoadError, table_load_bytes

KINDS = [k.value for k in ColumnKind]
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")     # Excel/Sheets run these as a formula
OP_SYMBOLS = {"eq": "=", "ne": "≠", "gt": ">", "gte": "≥", "lt": "<", "lte": "≤"}


# ------------------------------------------------------------------ table and schema

def load_table(name: str, raw: bytes, sheet_index: int = 0):
    return table_load_bytes(name, raw, sheet_index=sheet_index)


def guess_kinds(df: pd.DataFrame) -> list[str]:
    """أي سر تقني في أي خلية أو عنوان = SecretInTable والملف يتمنع كله (docs/SECRETS_RULE.md)."""
    check_table(df)
    return [hend_classify(c, df[c].tolist()).value for c in df.columns]


def build_schema(df: pd.DataFrame, kinds: list[str], detect) -> TableSchema:
    """kinds come from the guess, possibly corrected by the user. A header is shown to the LLM only
    if detect() finds nothing in it (with_safe_labels)."""
    if len(kinds) != df.shape[1]:
        raise ValueError("one kind per column")
    schema = TableSchema.from_columns(list(zip(df.columns, kinds)))
    return schema.with_safe_labels(detect)


def columns_view(schema: TableSchema) -> list[dict]:
    """Rows for the column table on screen: what the LLM will and will not see."""
    public = schema.public_view()
    out = []
    for alias in schema.aliases():
        spec = schema.get(alias)
        out.append({"alias": alias, "name": spec.real_name, "kind": spec.kind.value,
                    "sent": alias in public, "label_sent": bool(public.get(alias, {}).get("label"))})
    return out


# ------------------------------------------------------------------ the plan

def llm_available() -> bool:
    return bool(os.environ.get("GOVSHIELD_LLM_API_KEY")) and bool(os.environ.get("GOVSHIELD_LLM_MODEL"))


def make_provider():
    from govshield_data import AnthropicProvider
    return AnthropicProvider()


def ask(question: str, schema: TableSchema, detect, n_rows: int, provider=None,
        df: pd.DataFrame | None = None) -> PlannedQuery:
    """With the table: through the Agent (a refused plan is asked again, up to 3 times). Nothing is
    computed here; run() does that after the user approves."""
    if df is None:
        return request_plan(question, schema, provider or make_provider(), detect, n_rows=n_rows)
    agent = Agent(provider or make_provider(), detect, table_check=scan_for_secrets, alias_values=alias_values)
    p = agent.propose(question, schema, df)
    if p.status == "ready":
        return PlannedQuery(p.plan, GatedQuestion(p.question_sent))
    if p.status == "declined":
        raise PlanDeclined()
    if p.status == "rejected":
        raise PlanRejected(p.issues)
    if p.status == "error":
        raise LLMError(p.code)
    if p.code == "SECRET_IN_TABLE":
        raise SecretInTable(p.code)
    raise QuestionBlocked(p.code)


def manual_plan(question: str, plan_json: str, schema: TableSchema, detect, n_rows: int) -> PlannedQuery:
    """No API key: the user writes the plan JSON. It goes through the same parser and validator."""
    gated = gate_question(question, detect)
    try:
        raw = json.loads(plan_json)
    except json.JSONDecodeError:
        raise PlanRejected([Issue("INVALID_JSON")]) from None
    plan = parse_and_validate(raw, schema, n_rows=n_rows)
    return PlannedQuery(plan, gated)


def error_key(exc: Exception) -> tuple[str, dict]:
    """Map an engine error to a translation key. Codes only, never values."""
    if isinstance(exc, SecretInTable):
        return "qa.err_secret_file", {}
    if isinstance(exc, DifferencingBlocked):
        return ("qa.err_too_many" if exc.code == "TOO_MANY_QUERIES" else "qa.err_differencing"), {}
    if isinstance(exc, QuestionBlocked):
        return "qa.err_question", {"code": exc.code}
    if isinstance(exc, PlanDeclined):
        return "qa.err_declined", {}
    if isinstance(exc, PlanRejected):
        codes = ", ".join(sorted({i.code for i in getattr(exc, "issues", [])})) or "INVALID_PLAN"
        return "qa.err_plan", {"code": codes}
    if isinstance(exc, LLMConfigError):
        return "qa.err_llm_config", {"code": exc.code}
    if isinstance(exc, LLMError):
        return "qa.err_llm", {"code": exc.code}
    if isinstance(exc, TableLoadError):
        return "qa.err_table", {"reason": str(exc)}
    return "qa.err_other", {"kind": type(exc).__name__}


def _col(schema: TableSchema, alias: str) -> str:
    spec = schema.get(alias)
    return spec.real_name if spec else alias


def describe_plan(plan, schema: TableSchema, t) -> list[str]:
    """The plan in words, with the real column names (this screen only)."""
    lines = []
    for f in plan.filters:
        op = f.op if hasattr(f.op, "upper") else str(f.op)
        if op in OP_SYMBOLS:
            cond = f"{_col(schema, f.column)} {OP_SYMBOLS[op]} {f.value}"
        elif op in ("in", "not_in"):
            cond = t(f"qa.op_{op}", col=_col(schema, f.column), values=", ".join(map(str, f.values or [])))
        elif op == "between":
            lo, hi = (f.values or [None, None])[:2]
            cond = t("qa.op_between", col=_col(schema, f.column), lo=lo, hi=hi)
        else:
            cond = t(f"qa.op_{op}", col=_col(schema, f.column))
        lines.append(t("qa.plan_filter", cond=cond))
    if plan.group_by:
        lines.append(t("qa.plan_group", cols=", ".join(_col(schema, a) for a in plan.group_by)))
    for m in plan.metrics:
        what = _col(schema, m.column) if m.column else t("qa.rows")
        lines.append(t("qa.plan_metric", op=t(f"qa.metric_{m.op}"), col=what, name=m.name))
    for o in plan.order_by:
        by = _col(schema, o.by) if schema.get(o.by) else o.by
        lines.append(t("qa.plan_order", by=by, dir=t(f"qa.dir_{o.direction}")))
    if plan.limit:
        lines.append(t("qa.plan_limit", n=plan.limit))
    return lines


# ------------------------------------------------------------------ run and export

def run(plan, schema: TableSchema, df: pd.DataFrame, lang: str, detect=None, guard: DifferencingGuard | None = None):
    """guard: واحد لكل جلسة (DifferencingGuard). لو سؤال بيعرّف مجموعة صغيرة بالطرح من سؤال قبله يرمي DifferencingBlocked."""
    if guard is not None:
        guard.check_and_record(plan, schema, df)
    policy = OutputPolicy(lang=lang, label_is_sensitive=(lambda s: bool(detect(s))) if detect else None)
    return run_protected(plan, schema, df, policy)


def result_frame(protected, schema: TableSchema) -> pd.DataFrame:
    names = [_col(schema, c.name) if c.role == "group" else c.name for c in protected.columns]
    data = protected.to_jsonable()["rows"]
    return pd.DataFrame(data, columns=names)


def _safe_cell(v):
    if isinstance(v, str) and v.startswith(FORMULA_START):
        return "'" + v
    return v


def safe_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Formula injection: a cell like =HYPERLINK(...) must open as text, not run."""
    out = df.copy()
    out.columns = [_safe_cell(str(c)) for c in out.columns]
    return out.apply(lambda col: col.map(_safe_cell))


def export_csv(df: pd.DataFrame) -> bytes:
    return safe_frame(df).to_csv(index=False).encode("utf-8-sig")      # BOM: Excel shows Arabic right


def export_xlsx(df: pd.DataFrame) -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Result"
    safe = safe_frame(df)
    ws.append(list(safe.columns))
    for row in safe.itertuples(index=False):
        ws.append(list(row))
    for row in ws.iter_rows():
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"              # never a formula, even if it starts with '
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def session_guard(state, df: pd.DataFrame) -> DifferencingGuard:
    """واحد لكل جدول في الجلسة. المفتاح hash للمحتوى، فإعادة رفع نفس الملف مبتمسحش التاريخ."""
    digest = hashlib.sha256(df.to_csv(index=False).encode("utf-8")).hexdigest()
    guards = state.setdefault("qa_guards", {})
    if digest not in guards:
        guards[digest] = DifferencingGuard(min_group=OutputPolicy().min_group_size)
    return guards[digest]


# ------------------------------------------------------------------ Streamlit tab

def render(st, t, detect, lang: str) -> None:
    st.subheader(t("qa.subheader"))
    st.caption(t("qa.privacy_note"))
    if detect is None:
        st.error(t("qa.no_engine"))
        return

    up = st.file_uploader(t("qa.upload"), type=["csv", "xlsx", "txt"], key="qa_upload")
    if up is None:
        st.info(t("rev.upload_first"))
        return

    sheet = int(st.number_input(t("qa.sheet"), min_value=1, value=1, step=1, key="qa_sheet")) - 1
    file_id = f"{up.name}-{up.size}-{sheet}"
    if st.session_state.get("qa_file_id") != file_id:
        for k in ("qa_table", "qa_planned", "qa_result", "qa_error", "qa_columns"):
            st.session_state.pop(k, None)
        st.session_state.qa_file_id = file_id
        try:
            st.session_state.qa_table = load_table(up.name, up.getvalue(), sheet)
        except Exception as exc:                       # guard errors (size, signature...) and TableLoadError
            key, kw = error_key(exc)
            msg = getattr(exc, "message", None)
            st.error(t("qa.err_table", reason=msg) if msg else t(key, **kw))
            return
    table = st.session_state.get("qa_table")
    if table is None:
        return
    df = table.df

    st.caption(t("qa.loaded", rows=table.n_rows, cols=table.n_cols))
    if table.warnings:
        st.caption(t("qa.cleaned"))

    # ---- 1. columns: guessed kinds, the user corrects them
    st.markdown(t("qa.step_columns"))
    st.caption(t("qa.columns_note"))
    if "qa_columns" not in st.session_state:       # مرة واحدة لكل ملف: الفحص مش رخيص
        try:
            st.session_state.qa_columns = (guess_kinds(df), unsure_columns(df))
        except SecretInTable as exc:
            st.session_state.qa_columns = exc
    if isinstance(st.session_state.qa_columns, SecretInTable):
        st.error(t("qa.err_secret_file"))          # الملف كله ممنوع
        return
    guess, unsure = st.session_state.qa_columns
    if unsure:
        st.warning(t("qa.needs_confirm", cols=", ".join(unsure)))
    edited = st.data_editor(
        pd.DataFrame({"column": list(df.columns), "kind": guess}),
        hide_index=True, disabled=["column"], key=f"qa_kinds_{file_id}",
        column_config={
            "column": st.column_config.TextColumn(t("col.column")),
            "kind": st.column_config.SelectboxColumn(t("qa.kind"), options=KINDS, required=True),
        })
    kinds = list(edited["kind"])
    schema = build_schema(df, kinds, detect)
    view = pd.DataFrame([{t("qa.alias"): c["alias"], t("col.column"): c["name"], t("qa.kind"): c["kind"],
                          t("qa.sent"): "✓" if c["sent"] else "✗",
                          t("qa.label_sent"): "✓" if c["label_sent"] else "✗"} for c in columns_view(schema)])
    with st.expander(t("qa.what_llm_sees")):
        st.dataframe(view, hide_index=True)
        st.code(json.dumps(schema.public_view(), ensure_ascii=False, indent=1), language="json")
    hidden = [c["name"] for c in columns_view(schema) if c["kind"] in {k.value for k in BLOCKED_KINDS}]
    if hidden:
        st.caption(t("qa.hidden_cols", n=len(hidden)))
    confirmed = st.checkbox(t("qa.confirm_kinds"), key=f"qa_confirm_{file_id}")

    # ---- 2. question -> plan
    st.markdown(t("qa.step_question"))
    question = st.text_area(t("qa.question"), key="qa_question", height=80,
                            placeholder=t("qa.question_placeholder"))
    use_llm = llm_available()
    plan_json = None
    if not use_llm:
        st.info(t("qa.no_llm"))
        plan_json = st.text_area(t("qa.manual_plan"), key="qa_plan_json", height=140,
                                 value='{"version": 1, "group_by": [], "metrics": [{"op": "count", "as": "n"}]}')
    if st.button(t("qa.make_plan"), type="primary", disabled=not confirmed, key="qa_make_plan"):
        st.session_state.pop("qa_result", None)
        st.session_state.pop("qa_planned", None)
        st.session_state.pop("qa_error", None)
        with st.spinner(t("qa.planning")):
            try:
                if use_llm:
                    planned = ask(question, schema, detect, len(df), df=df)
                else:
                    planned = manual_plan(question, plan_json or "", schema, detect, len(df))
                st.session_state.qa_planned = (planned, kinds)
            except Exception as exc:
                st.session_state.qa_error = error_key(exc)
    if not confirmed:
        st.caption(t("qa.confirm_first"))
    if st.session_state.get("qa_error"):
        key, kw = st.session_state.qa_error
        st.error(t(key, **kw))

    stored = st.session_state.get("qa_planned")
    if not stored:
        return
    planned, plan_kinds = stored
    if plan_kinds != kinds:                       # columns changed after planning: plan is stale
        st.warning(t("qa.stale_plan"))
        return

    # ---- 3. review + approve
    st.markdown(t("qa.step_review"))
    if planned.gated.text != question:
        st.caption(t("qa.question_sent", text=planned.gated.text))
    for line in describe_plan(planned.plan, schema, t):
        st.markdown("- " + line)
    with st.expander(t("qa.plan_json")):
        st.code(planned.plan.model_dump_json(by_alias=True, exclude_none=True, indent=1), language="json")
    if st.button(t("qa.approve"), key="qa_approve"):
        try:
            st.session_state.qa_result = run(planned.plan, schema, df, lang, detect,
                                             guard=session_guard(st.session_state, df))
        except Exception as exc:
            st.session_state.pop("qa_result", None)
            key, kw = error_key(exc)
            st.error(t(key, **kw))

    # ---- 4. result + export
    res = st.session_state.get("qa_result")
    if res is None:
        return
    st.markdown(t("qa.step_result"))
    out = result_frame(res, schema)
    st.dataframe(out, hide_index=True)
    for n in res.notices:
        st.warning(n.text)
    c1, c2 = st.columns(2)
    c1.download_button(t("qa.export_csv"), export_csv(out), "govshield_result.csv", "text/csv", key="qa_csv")
    c2.download_button(t("qa.export_xlsx"), export_xlsx(out), "govshield_result.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="qa_xlsx")
