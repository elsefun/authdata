"""把 ADS 结果转成 ECharts option，前端直接 setOption 即可出图。

两种模式：
- 通用（auto）：只看列画像，出 4 张数据质量图，任何时候都能出，永远兜底。
- 领域：按 meta["domain"] 选模板，模板只决定"用哪几张图、怎么排"，
  具体每张图能不能画仍然取决于数据里有没有对应的列 —— 缺列就跳过那一张。

所有图都读 ADS 的四张聚合表（trend / group / hist / pair），不再直接扫明细。
"""
from __future__ import annotations

from datetime import datetime

ACCENT = "#5b8cff"
ACCENT_2 = "#3ddc97"
ACCENT_3 = "#ffb454"
PALETTE = [ACCENT, ACCENT_2, ACCENT_3, "#a06bff", "#4ecdc4", "#ff7a7a", "#7aa2ff", "#c3e88d"]
TEXT = "#e7e9ee"
DIM = "#8b93a1"
GRID = "rgba(255,255,255,0.06)"

GRAIN_LABEL = {"day": "按日", "month": "按月", "quarter": "按季度", "year": "按年"}

# 列名里出现这些词，说明它大概率是金额/数量或业务分类
AMOUNT_HINTS = ("金额", "收支", "收入", "支出", "费用", "成本", "利润", "销售额", "销量",
                "余额", "amount", "price", "cost", "revenue", "sales")
SUBJECT_HINTS = ("科目", "类别", "分类", "类型", "account", "category", "type")


def _num(value: str, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fmt(value: float) -> str:
    if abs(value) >= 10000:
        return f"{value / 10000:.1f}万"
    if value == int(value):
        return str(int(value))
    return f"{value:.2f}"


def _base() -> dict:
    return {
        "backgroundColor": "transparent",
        "title": {"text": "", "show": False},
        "tooltip": {"trigger": "axis", "backgroundColor": "#1b2027", "borderWidth": 0,
                    "textStyle": {"color": TEXT, "fontSize": 12}},
        "grid": {"left": 8, "right": 20, "top": 30, "bottom": 8, "containLabel": True},
        "textStyle": {"color": DIM},
    }


def _axis(kind: str, data=None, gap: bool = False) -> dict:
    axis = {
        "type": kind,
        "axisLine": {"lineStyle": {"color": GRID}},
        "axisTick": {"show": False},
        "axisLabel": {"color": DIM, "fontSize": 11},
    }
    if kind == "category":
        axis["data"] = data or []
        axis["axisLabel"]["interval"] = 0
        if gap:
            axis["axisLabel"]["rotate"] = 30
    else:
        axis["splitLine"] = {"lineStyle": {"color": GRID}}
    return axis


# —— 6 个渲染器 ——
def _line_chart(chart_id: str, title: str, periods: list[str], values: list[float],
                name: str, color: str = ACCENT) -> dict:
    option = _base()
    option.update({
        "xAxis": _axis("category", periods, gap=len(periods) > 8),
        "yAxis": _axis("value"),
        "series": [{
            "name": name, "type": "line", "smooth": True, "symbolSize": 5,
            "data": values,
            "lineStyle": {"width": 2, "color": color},
            "itemStyle": {"color": color},
            "areaStyle": {"color": "rgba(91,140,255,0.13)"},
        }],
    })
    return {"id": chart_id, "title": title, "height": 280, "option": option}


def _donut_chart(chart_id: str, title: str, pairs: list[tuple[str, float]], height: int = 320) -> dict:
    option = _base()
    option["tooltip"] = {"trigger": "item", "backgroundColor": "#1b2027", "borderWidth": 0,
                         "textStyle": {"color": TEXT, "fontSize": 12}}
    option["grid"] = None
    option.update({
        "legend": {"bottom": 0, "textStyle": {"color": DIM}, "itemHeight": 8, "itemWidth": 12},
        "series": [{
            "type": "pie",
            "radius": ["42%", "68%"],
            "center": ["50%", "45%"],
            "data": [{"name": name, "value": round(value, 2)} for name, value in pairs],
            "label": {"color": DIM, "fontSize": 11},
            "itemStyle": {"borderColor": "#0d0f13", "borderWidth": 2},
            "color": PALETTE,
        }],
    })
    return {"id": chart_id, "title": title, "height": height, "option": option}


def _bar_chart(chart_id: str, title: str, pairs: list[tuple[str, float]], height: int = 320) -> dict:
    labels = [p[0] for p in pairs][::-1]
    values = [round(p[1], 2) for p in pairs][::-1]
    option = _base()
    option["grid"] = {"left": 8, "right": 28, "top": 16, "bottom": 8, "containLabel": True}
    option.update({
        "xAxis": _axis("value"),
        "yAxis": _axis("category", labels),
        "series": [{
            "type": "bar",
            # 数值标签提前格式化成字符串，否则千万级数字会把右侧挤爆
            "data": [{"value": round(v, 2), "label": {"formatter": _fmt(v)}} for v in values],
            "barMaxWidth": 14,
            "itemStyle": {"color": ACCENT_2, "borderRadius": [0, 4, 4, 0]},
            "label": {"show": True, "position": "right", "color": DIM, "fontSize": 11},
        }],
    })
    return {"id": chart_id, "title": title, "height": max(200, 60 + 26 * len(pairs)), "option": option}


def _hist_chart(chart_id: str, title: str, buckets: list[tuple[float, float, float]],
                name: str) -> dict:
    labels = [f"{_fmt(lo)}~{_fmt(hi)}" for lo, hi, _ in buckets]
    option = _base()
    option.update({
        "xAxis": _axis("category", labels, gap=True),
        "yAxis": _axis("value"),
        "series": [{
            "name": name, "type": "bar", "data": [round(cnt, 0) for _, _, cnt in buckets],
            "barMaxWidth": 34,
            "itemStyle": {"color": ACCENT, "borderRadius": [4, 4, 0, 0]},
        }],
    })
    return {"id": chart_id, "title": title, "height": 280, "option": option}


def _box_chart(chart_id: str, title: str, name: str,
               stats: list[float]) -> dict:
    option = _base()
    option["tooltip"] = {"trigger": "item", "backgroundColor": "#1b2027", "borderWidth": 0,
                         "textStyle": {"color": TEXT, "fontSize": 12}}
    option.update({
        "xAxis": _axis("category", [name]),
        "yAxis": _axis("value"),
        "series": [{
            "type": "boxplot",
            "data": [[round(v, 2) for v in stats]],
            "boxWidth": [24, 48],
            "itemStyle": {"color": "rgba(91,140,255,0.18)", "borderColor": ACCENT,
                          "borderWidth": 1.6},
        }],
    })
    return {"id": chart_id, "title": title, "height": 240, "option": option}


def _heat_chart(chart_id: str, title: str, rows: list[str], cols: list[str],
                matrix: list[list[float]]) -> dict:
    data = [[c, r, matrix[r][c]] for r in range(len(rows)) for c in range(len(cols))]
    values = [cell[2] for cell in data if cell[2]]
    option = _base()
    option["tooltip"] = {"trigger": "item", "backgroundColor": "#1b2027", "borderWidth": 0,
                         "textStyle": {"color": TEXT, "fontSize": 12}}
    option.update({
        "grid": {"left": 8, "right": 16, "top": 16, "bottom": 56, "containLabel": True},
        "xAxis": _axis("category", cols, gap=True),
        "yAxis": _axis("category", rows),
        "visualMap": {
            "min": min(values) if values else 0,
            "max": max(values) if values else 1,
            "calculable": False,
            "orient": "horizontal",
            "left": "center",
            "bottom": 0,
            "itemHeight": 80,
            "textStyle": {"color": DIM, "fontSize": 11},
            "inRange": {"color": ["#1b2330", ACCENT, ACCENT_2]},
        },
        "series": [{
            "type": "heatmap", "data": data,
            "label": {"show": False},
            "itemStyle": {"borderColor": "#0d0f13", "borderWidth": 1},
        }],
    })
    return {"id": chart_id, "title": title, "height": max(240, 90 + 28 * len(rows)), "option": option}


# —— 从聚合结果里取数 ——
def _pick(columns: list[str], hints: tuple[str, ...]) -> str:
    for keyword in hints:
        for column in columns:
            if keyword.lower() in column.lower():
                return column
    return ""


def _span_days(first: str, last: str) -> int:
    try:
        return (datetime.strptime(last[:10], "%Y-%m-%d") - datetime.strptime(first[:10], "%Y-%m-%d")).days
    except ValueError:
        return 0


def _trend_series(ctx: dict, measure: str) -> tuple[str, list[tuple[str, float]]]:
    """按数据跨度选粒度：>3 年按年、>1 年按季度、<1 年按月、<60 天按日。

    不能只看"点数够不够细"——月度数据在按日粒度下也只有 24 个点，会被误判成
    日趋势，x 轴就变成每月 1 号的假日期了。
    """
    rows = [r for r in ctx["trend"] if len(r) >= 6 and r[3] == measure]
    by_grain = {
        grain: sorted((r for r in rows if r[1] == grain), key=lambda r: r[2])
        for grain in ("day", "month", "quarter", "year")
    }
    available = [grain for grain in ("day", "month", "quarter", "year") if by_grain[grain]]
    if not available:
        return "", []

    days = by_grain["day"]
    span = _span_days(days[0][2], days[-1][2]) if days else 0
    if span <= 60:
        target = "day"
    elif span <= 365:
        target = "month"
    elif span <= 365 * 3:
        target = "quarter"
    else:
        target = "year"

    order = ["day", "month", "quarter", "year"]
    chosen = target if target in available else available[0]

    # 跨度规则会往粗了选，但月度数据被压成季度会丢信息。只要更细的一档
    # 点数仍然不超过 60、而且确实比粗档更细，就用细的（只上浮一档，保持可预期）。
    index = order.index(chosen)
    if index > 0:
        finer = order[index - 1]
        fine_series = by_grain.get(finer) or []
        if fine_series and len(fine_series) <= 60 and len(fine_series) > len(by_grain[chosen]):
            chosen = finer

    # 兜底：真落到很细的档而且点太多，就往粗了退，别把图挤成毛线
    while len(by_grain[chosen]) > 60 and order.index(chosen) < len(order) - 1:
        chosen = order[order.index(chosen) + 1]

    points = [(r[2], _num(r[5])) for r in by_grain[chosen]]
    return chosen, points


def _group_pairs(ctx: dict, measure: str, dim: str = "") -> tuple[str, list[tuple[str, float]]]:
    """取某个维度上的聚合值，按大小倒序；不指定维度就用第一个有数据的。"""
    rows = [r for r in ctx["group"] if len(r) >= 5 and r[1] == measure]
    if not dim:
        if not rows:
            return "", []
        dim = rows[0][0]
    pairs = [(r[2], _num(r[4])) for r in rows if r[0] == dim]
    pairs.sort(key=lambda p: -p[1])
    return dim, pairs


def _hist_stats(ctx: dict, column: str) -> list[float]:
    """一行一列的分位：min / p25 / p50 / p75 / max，给箱线图用。"""
    for row in ctx["quant"]:
        if len(row) >= 6 and row[0] == column:
            return [_num(row[i]) for i in range(1, 6)]
    return []


def _hist_buckets(ctx: dict, column: str) -> list[tuple[float, float, float]]:
    rows = [r for r in ctx["hist"] if len(r) >= 5 and r[0] == column]
    rows.sort(key=lambda r: _num(r[1]))
    return [(_num(r[2]), _num(r[3]), _num(r[4])) for r in rows]


def _cross_matrix(ctx: dict) -> tuple[str, str, list[str], list[str], list[list[float]]]:
    rows = [r for r in ctx["pair"] if len(r) >= 6 and r[0] == "cross"]
    if not rows:
        return "", "", [], [], []
    col_a, col_b = rows[0][1], rows[0][2]
    row_names, col_names = [], []
    for r in rows:
        if r[3] not in row_names:
            row_names.append(r[3])
        if r[4] not in col_names:
            col_names.append(r[4])
    cell = {(r[3], r[4]): _num(r[5]) for r in rows}
    matrix = [[cell.get((a, b), 0.0) for b in col_names] for a in row_names]
    return col_a, col_b, row_names, col_names, matrix


# —— 通用 4 张（兜底，任何时候都能出） ——
def _quality_chart(ctx: dict) -> dict:
    quality = ctx["quality"]
    names = [r[1] for r in quality if len(r) > 1]
    option = _base()
    option["tooltip"] = {"trigger": "axis", "valueFormatter": "{value}%",
                         "backgroundColor": "#1b2027", "borderWidth": 0,
                         "textStyle": {"color": TEXT, "fontSize": 12}}
    option.update({
        "legend": {"right": 0, "top": 0, "textStyle": {"color": DIM}, "itemHeight": 8, "itemWidth": 12},
        "xAxis": _axis("category", names, gap=len(names) > 6),
        "yAxis": dict(_axis("value"), axisLabel={"color": DIM, "formatter": "{value}%"}),
        "series": [
            {"name": "缺失率", "type": "bar", "barMaxWidth": 18,
             "data": [round(_num(r[5]) * 100, 2) for r in quality],
             "itemStyle": {"color": ACCENT, "borderRadius": [4, 4, 0, 0]}},
            {"name": "可疑值率", "type": "bar", "barMaxWidth": 18,
             "data": [round(_num(r[6]) / _num(r[3], 1) * 100, 2) for r in quality],
             "itemStyle": {"color": ACCENT_3, "borderRadius": [4, 4, 0, 0]}},
        ],
    })
    return {"id": "quality", "title": "各字段缺失与可疑值", "height": 280, "option": option}


def _generic(ctx: dict) -> list[dict]:
    quality = ctx["quality"]
    top = ctx["top"]
    names = [r[1] for r in quality if len(r) > 1]
    charts = [_quality_chart(ctx)]

    distinct = [_num(r[7]) for r in quality]
    option = _base()
    option["grid"] = {"left": 8, "right": 24, "top": 16, "bottom": 8, "containLabel": True}
    option.update({
        "xAxis": _axis("value"),
        "yAxis": _axis("category", names[::-1]),
        "series": [{"type": "bar", "data": distinct[::-1], "barMaxWidth": 14,
                    "itemStyle": {"color": ACCENT_2, "borderRadius": [0, 4, 4, 0]}}],
    })
    charts.append({"id": "distinct", "title": "各字段唯一值数量",
                   "height": max(220, 40 + 26 * len(names)), "option": option})

    numeric = [r for r in quality if len(r) > 2 and r[2] == "numeric"]
    if numeric:
        option = _base()
        option.update({
            "legend": {"right": 0, "top": 0, "textStyle": {"color": DIM}, "itemHeight": 8, "itemWidth": 12},
            "xAxis": _axis("category", [r[1] for r in numeric], gap=len(numeric) > 5),
            "yAxis": _axis("value"),
            "series": [
                {"name": "最小", "type": "bar", "data": [round(_num(r[8]), 2) for r in numeric],
                 "itemStyle": {"color": ACCENT, "borderRadius": [4, 4, 0, 0]}},
                {"name": "平均", "type": "bar", "data": [round(_num(r[10]), 2) for r in numeric],
                 "itemStyle": {"color": ACCENT_2, "borderRadius": [4, 4, 0, 0]}},
                {"name": "最大", "type": "bar", "data": [round(_num(r[9]), 2) for r in numeric],
                 "itemStyle": {"color": ACCENT_3, "borderRadius": [4, 4, 0, 0]}},
            ],
        })
        charts.append({"id": "numeric", "title": "数值字段的最小/平均/最大", "height": 280, "option": option})

    text_rows = [
        r for r in quality
        if len(r) > 7 and r[2] == "text" and r[1] != "来源文件" and 2 <= _num(r[7]) <= 20
    ]
    text_rows.sort(key=lambda r: _num(r[7]), reverse=True)
    if text_rows:
        target = text_rows[0][1]
        pairs = [(r[1], _num(r[2])) for r in top if r[0] == target]
        if pairs:
            charts.append(_donut_chart("top", f"「{target}」取值分布 Top {len(pairs)}", pairs))
    return charts


# —— 财务金融：时间 × 金额 × 科目 ——
def _finance(ctx: dict) -> list[dict]:
    columns = list(ctx["meta"].get("columns") or [])
    amount = _pick(columns, AMOUNT_HINTS)
    if not amount:
        numeric = [r[1] for r in ctx["quality"] if len(r) > 2 and r[2] == "numeric"]
        amount = numeric[0] if numeric else ""
    subject = _pick(columns, SUBJECT_HINTS)
    if not subject:
        subject = ctx["group"][0][0] if ctx["group"] else ""
    if not amount:
        return []

    charts: list[dict] = []

    # 1) 收支趋势：按数据跨度自动选粒度
    grain, points = _trend_series(ctx, amount)
    if len(points) >= 2:
        charts.append(_line_chart(
            "finance_trend", f"{amount} · {GRAIN_LABEL.get(grain, '')}趋势",
            [p[0] for p in points], [round(p[1], 2) for p in points], amount,
        ))

    # 2) 科目构成 + 3) 科目排名
    dim, pairs = _group_pairs(ctx, amount, subject)
    if pairs:
        top_pairs = pairs[:8]
        rest = sum(v for _, v in pairs[8:])
        if rest:
            top_pairs.append(("其他", rest))
        charts.append(_donut_chart("finance_mix", f"「{dim}」构成", top_pairs))
        charts.append(_bar_chart("finance_rank", f"「{dim}」金额 Top {min(len(pairs), 10)}",
                                 pairs[:10]))

    # 4) 相邻期变化率：单期暴涨暴跌最值得盯
    if len(points) >= 3:
        changes = []
        for index in range(1, len(points)):
            previous = points[index - 1][1]
            current = points[index][1]
            rate = (current - previous) / abs(previous) * 100 if previous else 0.0
            changes.append((points[index][0], round(rate, 2)))
        changes = changes[-12:]
        option = _base()
        option.update({
            "xAxis": _axis("category", [c[0] for c in changes], gap=len(changes) > 8),
            "yAxis": dict(_axis("value"), axisLabel={"color": DIM, "formatter": "{value}%"}),
            "series": [{
                "type": "bar", "barMaxWidth": 26,
                "data": [{"value": c[1],
                          "itemStyle": {"color": ACCENT_2 if c[1] >= 0 else ACCENT_3,
                                        "borderRadius": [4, 4, 0, 0]}} for c in changes],
            }],
        })
        charts.append({"id": "finance_change",
                       "title": f"{amount} · 相邻期变化率（{GRAIN_LABEL.get(grain, '')}）",
                       "height": 280, "option": option})

    # 5) 金额箱线：找异常凭证
    stats = _hist_stats(ctx, amount)
    if stats and stats[4] > stats[0]:
        charts.append(_box_chart("finance_box", f"{amount} 分布与异常范围", amount, stats))

    return charts


# —— 领域模板共用组件：只从实际有数据的聚合结果里选列，缺条件就跳过 ——
def _ranked(names: list[str], hints: tuple[str, ...]) -> list[str]:
    """按领域关键词排列候选列；没命中的列仍保留在后面作兜底。"""
    def score(name: str) -> int:
        low = name.lower()
        for index, keyword in enumerate(hints):
            if keyword.lower() in low:
                return len(hints) - index
        return 0

    return sorted(dict.fromkeys(names), key=lambda name: -score(name))


def _trend_for(ctx: dict, hints: tuple[str, ...]) -> tuple[str, str, list[tuple[str, float]]]:
    available = [r[3] for r in ctx["trend"] if len(r) >= 6]
    for measure in _ranked(available, hints):
        grain, points = _trend_series(ctx, measure)
        if len(points) >= 2:
            return measure, grain, points
    return "", "", []


def _trend_block(ctx: dict, chart_id: str, hints: tuple[str, ...]) -> dict | None:
    measure, grain, points = _trend_for(ctx, hints)
    if not points:
        return None
    return _line_chart(chart_id, f"{measure} · {GRAIN_LABEL.get(grain, '')}趋势",
                       [p[0] for p in points], [round(p[1], 2) for p in points], measure)


def _mix_rank(ctx: dict, prefix: str, measure_hints: tuple[str, ...],
              dim_hints: tuple[str, ...]) -> list[dict]:
    measures = [r[1] for r in ctx["group"] if len(r) >= 5]
    dims = [r[0] for r in ctx["group"] if len(r) >= 5]
    for measure in _ranked(measures, measure_hints):
        for wanted_dim in _ranked(dims, dim_hints):
            dim, pairs = _group_pairs(ctx, measure, wanted_dim)
            if not pairs:
                continue
            top_pairs = pairs[:8]
            rest = sum(value for _, value in pairs[8:])
            if rest:
                top_pairs.append(("其他", rest))
            return [
                _donut_chart(f"{prefix}_mix", f"「{dim}」{measure}构成", top_pairs),
                _bar_chart(f"{prefix}_rank", f"「{dim}」{measure} Top {min(len(pairs), 10)}", pairs[:10]),
            ]
    return []


def _change_block(ctx: dict, chart_id: str, hints: tuple[str, ...]) -> dict | None:
    """相邻期变化率，宏观、财务等关注环比/同比的领域使用。"""
    measure, grain, points = _trend_for(ctx, hints)
    if len(points) < 3:
        return None
    changes = []
    for index in range(1, len(points)):
        previous, current = points[index - 1][1], points[index][1]
        rate = (current - previous) / abs(previous) * 100 if previous else 0.0
        changes.append((points[index][0], round(rate, 2)))
    changes = changes[-12:]
    option = _base()
    option.update({
        "xAxis": _axis("category", [c[0] for c in changes], gap=len(changes) > 8),
        "yAxis": dict(_axis("value"), axisLabel={"color": DIM, "formatter": "{value}%"}),
        "series": [{
            "name": "变化率", "type": "bar", "barMaxWidth": 26,
            "data": [{"value": c[1],
                      "itemStyle": {"color": ACCENT_2 if c[1] >= 0 else ACCENT_3,
                                    "borderRadius": [4, 4, 0, 0]}} for c in changes],
        }],
    })
    return {"id": chart_id, "title": f"{measure} · 相邻期变化率（{GRAIN_LABEL.get(grain, '')}）",
            "height": 280, "option": option}


def _hist_block(ctx: dict, chart_id: str, hints: tuple[str, ...]) -> dict | None:
    columns = [r[0] for r in ctx["hist"] if len(r) >= 5]
    for column in _ranked(columns, hints):
        buckets = _hist_buckets(ctx, column)
        if buckets:
            return _hist_chart(chart_id, f"{column} 分布", buckets, column)
    return None


def _box_block(ctx: dict, chart_id: str, hints: tuple[str, ...]) -> dict | None:
    columns = [r[0] for r in ctx["quant"] if len(r) >= 6]
    for column in _ranked(columns, hints):
        stats = _hist_stats(ctx, column)
        if stats and stats[4] > stats[0]:
            return _box_chart(chart_id, f"{column} 分布与异常范围", column, stats)
    return None


def _cross_heat_block(ctx: dict, chart_id: str) -> dict | None:
    col_a, col_b, rows, cols, matrix = _cross_matrix(ctx)
    if len(rows) < 2 or len(cols) < 2:
        return None
    return _heat_chart(chart_id, f"{col_a} × {col_b} 交叉热度", rows, cols, matrix)


def _corr_heat_block(ctx: dict, chart_id: str) -> dict | None:
    """数值指标两两相关性；底层 pair 表已为所有入选指标算好 CORR。"""
    rows = [r for r in ctx["pair"] if len(r) >= 6 and r[0] == "corr"]
    if not rows:
        return None
    names = []
    for row in rows:
        for name in (row[1], row[2]):
            if name not in names:
                names.append(name)
    if len(names) < 2:
        return None
    values = {(r[1], r[2]): _num(r[5]) for r in rows}
    matrix = []
    for a in names:
        line = []
        for b in names:
            if a == b:
                line.append(1.0)
            else:
                line.append(round(values.get((a, b), values.get((b, a), 0.0)), 4))
        matrix.append(line)
    return _heat_chart(chart_id, "数值指标相关性", names, names, matrix)


def _first_chart(*charts: dict | None) -> dict | None:
    return next((chart for chart in charts if chart), None)


# —— 学术科研：成果趋势、学科结构、机构/作者排名、引用或成绩分布 ——
ACADEMIC_MEASURES = ("发文", "论文", "成果", "引用", "被引", "影响因子", "成绩", "分数", "评分",
                     "数量", "citation", "score", "count", "value")
ACADEMIC_DISTRIBUTION = ("引用", "被引", "影响因子", "成绩", "分数", "评分", "citation", "score")
ACADEMIC_DIMS = ("学科", "专业", "研究方向", "领域", "机构", "作者", "期刊", "班级", "年级",
                 "field", "institution", "author", "journal", "category")


def _academic(ctx: dict) -> list[dict]:
    charts = []
    trend = _trend_block(ctx, "academic_trend", ACADEMIC_MEASURES)
    if trend:
        charts.append(trend)
    charts.extend(_mix_rank(ctx, "academic", ACADEMIC_MEASURES, ACADEMIC_DIMS))
    hist = _hist_block(ctx, "academic_hist", ACADEMIC_DISTRIBUTION)
    if hist:
        charts.append(hist)
    last = _first_chart(_cross_heat_block(ctx, "academic_heat"),
                        _box_block(ctx, "academic_box", ACADEMIC_DISTRIBUTION))
    if last:
        charts.append(last)
    return charts


# —— 宏观经济：指标趋势、结构、地区对比、增长率、指标联动 ——
MACRO_MEASURES = ("gdp", "cpi", "增长率", "增速", "同比", "环比", "投资", "消费", "出口", "进口",
                  "收入", "人口", "就业", "指数", "总额", "value", "amount")
MACRO_DIMS = ("地区", "国家", "省份", "城市", "行业", "产业", "指标", "region", "country", "industry")


def _macro(ctx: dict) -> list[dict]:
    charts = []
    trend = _trend_block(ctx, "macro_trend", MACRO_MEASURES)
    if trend:
        charts.append(trend)
    charts.extend(_mix_rank(ctx, "macro", MACRO_MEASURES, MACRO_DIMS))
    change = _change_block(ctx, "macro_change", MACRO_MEASURES)
    if change:
        charts.append(change)
    last = _first_chart(_corr_heat_block(ctx, "macro_corr"),
                        _cross_heat_block(ctx, "macro_heat"),
                        _box_block(ctx, "macro_box", MACRO_MEASURES))
    if last:
        charts.append(last)
    return charts


# —— 电商零售：销售趋势、品类/渠道构成、商品排名、订单分布、区域品类热度 ——
RETAIL_MEASURES = ("销售额", "销量", "订单", "客单价", "利润", "退款", "库存", "转化", "访客",
                   "金额", "数量", "sales", "revenue", "order", "amount", "qty")
RETAIL_DIMS = ("品类", "商品", "产品", "渠道", "地区", "城市", "店铺", "平台", "品牌",
               "category", "product", "channel", "region", "shop")


def _retail(ctx: dict) -> list[dict]:
    charts = []
    trend = _trend_block(ctx, "retail_trend", RETAIL_MEASURES)
    if trend:
        charts.append(trend)
    charts.extend(_mix_rank(ctx, "retail", RETAIL_MEASURES, RETAIL_DIMS))
    hist = _hist_block(ctx, "retail_hist", RETAIL_MEASURES)
    if hist:
        charts.append(hist)
    last = _first_chart(_cross_heat_block(ctx, "retail_heat"),
                        _box_block(ctx, "retail_box", RETAIL_MEASURES))
    if last:
        charts.append(last)
    return charts


# —— 工业制造：产量/良率趋势、缺陷结构、设备排名、工艺分布与参数联动 ——
INDUSTRY_MEASURES = ("良率", "合格率", "不良率", "产量", "缺陷", "不良", "废品", "故障", "停机",
                     "能耗", "温度", "压力", "转速", "时长", "数量", "yield", "defect", "output", "value")
INDUSTRY_DISTRIBUTION = ("温度", "压力", "转速", "能耗", "时长", "良率", "不良率", "产量")
INDUSTRY_DIMS = ("设备", "产线", "班组", "班次", "工序", "缺陷", "车间", "产品", "状态",
                 "machine", "line", "shift", "category")


def _industry(ctx: dict) -> list[dict]:
    charts = []
    trend = _trend_block(ctx, "industry_trend", INDUSTRY_MEASURES)
    if trend:
        charts.append(trend)
    charts.extend(_mix_rank(ctx, "industry", INDUSTRY_MEASURES, INDUSTRY_DIMS))
    hist = _hist_block(ctx, "industry_hist", INDUSTRY_DISTRIBUTION)
    if hist:
        charts.append(hist)
    last = _first_chart(_corr_heat_block(ctx, "industry_corr"),
                        _box_block(ctx, "industry_box", INDUSTRY_DISTRIBUTION),
                        _cross_heat_block(ctx, "industry_heat"))
    if last:
        charts.append(last)
    return charts


# —— 医疗健康：就诊趋势、科室/疾病构成、工作量、指标分布与异常范围 ——
MEDICAL_MEASURES = ("就诊", "入院", "检查", "人数", "年龄", "bmi", "血压", "收缩压", "舒张压",
                    "血糖", "检验", "指标值", "费用", "金额", "value", "score", "count")
MEDICAL_DISTRIBUTION = ("年龄", "bmi", "血压", "收缩压", "舒张压", "血糖", "检验", "指标值",
                        "value", "score")
MEDICAL_DIMS = ("科室", "疾病", "病种", "医生", "病区", "性别", "年龄段", "地区",
                "department", "dept", "disease", "doctor", "gender", "category")


def _medical(ctx: dict) -> list[dict]:
    charts = []
    trend = _trend_block(ctx, "medical_trend", MEDICAL_MEASURES)
    if trend:
        charts.append(trend)
    charts.extend(_mix_rank(ctx, "medical", MEDICAL_MEASURES, MEDICAL_DIMS))
    hist = _hist_block(ctx, "medical_hist", MEDICAL_DISTRIBUTION)
    if hist:
        charts.append(hist)
    last = _first_chart(_box_block(ctx, "medical_box", MEDICAL_DISTRIBUTION),
                        _cross_heat_block(ctx, "medical_heat"))
    if last:
        charts.append(last)
    return charts


# —— 人力资源：人员趋势、部门/职级构成、排名、薪酬绩效分布、组织结构热度 ——
HR_MEASURES = ("人数", "在编", "入职", "离职", "薪酬", "薪资", "工资", "绩效", "年龄", "工龄",
               "出勤", "加班", "数量", "headcount", "salary", "performance", "score", "value")
HR_DISTRIBUTION = ("薪酬", "薪资", "工资", "绩效", "年龄", "工龄", "salary", "performance", "score")
HR_DIMS = ("部门", "岗位", "职级", "职位", "学历", "性别", "地区", "离职原因",
           "department", "dept", "position", "level", "education", "category")


def _hr(ctx: dict) -> list[dict]:
    charts = []
    trend = _trend_block(ctx, "hr_trend", HR_MEASURES)
    if trend:
        charts.append(trend)
    charts.extend(_mix_rank(ctx, "hr", HR_MEASURES, HR_DIMS))
    hist = _hist_block(ctx, "hr_hist", HR_DISTRIBUTION)
    if hist:
        charts.append(hist)
    last = _first_chart(_cross_heat_block(ctx, "hr_heat"),
                        _box_block(ctx, "hr_box", HR_DISTRIBUTION))
    if last:
        charts.append(last)
    return charts


DOMAIN_BUILDERS = {
    "finance": _finance,
    "academic": _academic,
    "macro": _macro,
    "retail": _retail,
    "industry": _industry,
    "medical": _medical,
    "hr": _hr,
}


def build(meta: dict, blocks: dict[str, list[list[str]]]) -> dict:
    summary = blocks["SUMMARY"][0] if blocks["SUMMARY"] else []
    quality = blocks["QUALITY"]
    ctx = {
        "meta": meta,
        "summary": summary,
        "quality": quality,
        "top": blocks["TOP"],
        "trend": blocks.get("TREND") or [],
        "group": blocks.get("GROUP") or [],
        "quant": blocks.get("QUANT") or [],
        "hist": blocks.get("HIST") or [],
        "pair": blocks.get("PAIR") or [],
    }

    def cell(row: list, index: int) -> str:
        return row[index] if len(row) > index else ""

    kpis = [
        {"label": "数据行数", "value": _fmt(_num(cell(summary, 2)))},
        {"label": "字段数", "value": _fmt(_num(cell(summary, 3)))},
        {"label": "数值字段", "value": _fmt(_num(cell(summary, 4)))},
        {"label": "日期字段", "value": _fmt(_num(cell(summary, 5)))},
        {"label": "空单元格", "value": _fmt(_num(cell(summary, 6)))},
        {"label": "可疑值", "value": _fmt(_num(cell(summary, 7)))},
    ]

    domain = (meta.get("domain") or "auto").strip() or "auto"
    builder = DOMAIN_BUILDERS.get(domain)
    domain_charts = builder(ctx) if builder else []

    if domain_charts:
        # 领域模板最多 5 张业务图，末尾补一张数据质量图作为可信度提示
        charts = domain_charts[:5] + [_quality_chart(ctx)]
    else:
        # 没选领域、或该领域还没接：走通用 4 张，绝不空手
        charts = _generic(ctx)

    return {
        "dataset": {"id": meta["id"], "name": meta["name"], "rows": meta.get("rows"),
                    "domain": domain, "created_at": meta.get("created_at")},
        "generated_at": cell(summary, 8),
        "kpis": kpis,
        "charts": charts,
    }
