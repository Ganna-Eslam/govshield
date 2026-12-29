"""The model can ask for a look (dark, colours, icons, columns); only validated values come out."""
import pandas as pd

from govshield_data.code_check import check_code
from govshield_data.code_runner import run_code
from govshield_data.exports import build_files, html_report, svg_chart


def _df():
    return pd.DataFrame({"col_1": ["A", "A", "B", "B", "B"], "col_2": [10, 20, 30, 40, 50]})


PANELS = ("panels = [{'title': 'Total salary by city', 'chart': 'bar', "
          "'data': df.groupby('col_1')['col_2'].sum().reset_index()}%s]\n")


def test_style_is_an_allowed_name_and_runs():
    src = PANELS % "" + "style = {'theme': 'dark', 'icons': True, 'columns': 2, 'colors': ['#112233', '#aabbcc']}\n"
    assert check_code(src) == []
    out = run_code(src, _df())
    assert out["ok"]
    assert out["style"] == {"theme": "dark", "icons": True, "columns": 2, "colors": ["#112233", "#aabbcc"]}
    assert out["charts"][0]["icon"] == "money"            # guessed from the title


def test_invalid_style_values_are_dropped():
    src = PANELS % "" + ("style = {'theme': 'neon', 'colors': ['red', '#12345', '<script>', '#ABCDEF'], "
                         "'accent': 'url(x)', 'columns': 9, 'icons': 'yes', 'font': 'x'}\n")
    out = run_code(src, _df())
    assert out["ok"] and out["style"] == {"colors": ["#abcdef"]}


def test_panel_icon_and_colour_are_checked():
    src = PANELS % ", {'title': 'x', 'chart': 'pie', 'icon': 'star', 'color': '#ff0000', 'data': df.groupby('col_1')['col_2'].sum().reset_index()}"
    out = run_code(src, _df())
    assert out["ok"] and out["charts"][1]["icon"] == "star" and out["charts"][1]["color"] == "#ff0000"
    bad = PANELS.replace("'chart': 'bar',", "'chart': 'bar', 'icon': '<b>', 'color': 'red',") % ""
    one = run_code(bad, _df())["charts"][0]
    assert "icon" not in one and "color" not in one


def test_no_style_means_no_icon_and_empty_style():
    out = run_code(PANELS % "", _df())
    assert out["ok"] and out["style"] == {} and "icon" not in out["charts"][0]


def test_exports_follow_the_style():
    chart = {"chart": "bar", "title": "Salary", "icon": "money", "columns": ["a", "b"], "rows": [["x", "1"], ["y", "3"]]}
    style = {"theme": "dark", "columns": 2, "colors": ["#ff0000"]}
    page = html_report("T", [], [], [chart], "text", None, style)
    assert "#0b1424" in page and "\U0001F4B0" in page and "repeat(2,1fr)" in page and "#ff0000" in page
    light = html_report("T", [], [], [chart], "text")
    assert "#f1f5f9" in light and "#0b1424" not in light
    assert "#ff0000" in svg_chart(chart, 560, style) and "#2563eb" in svg_chart(chart)
    assert {f["format"] for f in build_files("T", ["a"], [["1"]], [chart], "r", style)} >= {"html", "docx", "xlsx"}


def test_hostile_values_never_reach_the_page():
    chart = {"chart": "bar", "title": "<img onerror=1>", "icon": "<x>", "color": "red;}</style><script>",
             "columns": ["a", "b"], "rows": [["x", "1"]]}
    page = html_report("T", [], [], [chart], "", None, {"colors": ["#fff;}</style><script>"], "background": "red"})
    assert "<script>" not in page and "<img onerror" not in page
