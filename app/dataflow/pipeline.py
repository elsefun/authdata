"""四层数据处理管道：HDFS 落地 → ODS → DWD → DWS → ADS。

全部通过 wsl.exe 调 WSL 里的 spark-sql 本地模式执行，SQL 文件写在数据集目录下。
"""
from __future__ import annotations

import csv
import json
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from agent.event_store import record as record_event

from . import cluster, ingest
from .wsl import (
    HDFS_ROOT,
    HDFS_URI,
    hdfs_mkdir,
    hdfs_put,
    hdfs_size,
    spark_sql_file,
    spark_sql_query,
)

DATASET_ROOT = ingest.DATASET_DIR
LAYERS = ("hdfs", "ods", "dwd", "dws", "ads")
LAYER_NAMES = {"hdfs": "上传 HDFS", "ods": "ODS 原始层", "dwd": "DWD 明细层",
               "dws": "DWS 汇总层", "ads": "ADS 应用层"}

_jobs: dict[str, dict] = {}
_lock = threading.Lock()


# —— 数据集元信息 ——
def _dir(ds_id: str) -> Path:
    return DATASET_ROOT / ds_id


def _meta_path(ds_id: str) -> Path:
    return _dir(ds_id) / "dataset.json"


def load_meta(ds_id: str) -> dict:
    path = _meta_path(ds_id)
    if not path.exists():
        raise KeyError(f"数据集不存在：{ds_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def save_meta(meta: dict) -> None:
    _meta_path(meta["id"]).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def meta_mtime(ds_id: str) -> float:
    """dataset.json 的修改时间，用来判断出图缓存是不是过期了（重跑四层就会变）。"""
    try:
        return _meta_path(ds_id).stat().st_mtime
    except OSError:
        return 0.0


def reconcile_stale() -> None:
    """应用启动时把上次没跑完的数据集标成失败。

    任务线程活在进程里，关窗口或被强杀后状态会永远停在 running，
    既跑不动也不允许重跑，这里统一收尾。
    """
    if not DATASET_ROOT.exists():
        return
    for path in DATASET_ROOT.glob("*/dataset.json"):
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if meta.get("status") != "running":
            continue
        meta["status"] = "failed"
        meta["error"] = meta.get("error") or "上次运行被中断（应用已重启）"
        for layer, state in (meta.get("layers") or {}).items():
            if state in {"pending", "running"}:
                meta["layers"][layer] = "failed"
        save_meta(meta)


def list_datasets() -> list[dict]:
    if not DATASET_ROOT.exists():
        return []
    items = []
    for path in sorted(DATASET_ROOT.glob("*/dataset.json"), reverse=True):
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        items.append({k: meta.get(k) for k in ("id", "name", "domain", "rows", "columns", "created_at", "status")}
                     | {"files": [str(f.get("name") or "") for f in (meta.get("files") or []) if f.get("name")]})
    return items


def create_dataset(paths: list[Path], name: str = "", domain: str = "auto") -> dict:
    """解析上传的文件、按列名并集合并、清洗成标准 CSV，落成一份数据集。

    domain 只是业务标签（财务/学术/宏观…），暂不影响处理，供后续按领域出图用。
    """
    if not paths:
        raise ValueError("没有收到文件")

    tables = []
    for path in paths:
        header, rows = ingest.read_table(path)
        tables.append((path.name, header, rows))

    header, rows = ingest.merge_tables(tables)
    ds_id = f"ds_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:4]}"
    ddir = _dir(ds_id)
    ddir.mkdir(parents=True, exist_ok=True)
    csv_path = ingest.write_standard_csv(ddir / "merged.csv", header, rows)
    data_path = ingest.write_data_csv(ddir / "data.csv", rows)

    meta = {
        "id": ds_id,
        "name": name or Path(paths[0]).stem,
        "domain": domain,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "files": [{"name": n, "rows": len(r), "columns": len(h)} for n, h, r in tables],
        "csv": str(csv_path),
        "data_csv": str(data_path),
        "columns": header,
        "column_types": ingest.infer_types(header, rows),
        "column_distinct": ingest.column_distinct(header, rows),
        "rows": len(rows),
        "status": "ready",
        "layers": {layer: "pending" for layer in LAYERS},
        "tables": {},
        "error": "",
    }
    save_meta(meta)
    return meta


# —— SQL 生成 ——
def _q(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _table_names(ds_id: str) -> dict:
    return {
        "ods": f"ods_lake.{ds_id}_ods",
        "dwd": f"dwd_lake.{ds_id}_dwd_long",
        "dws": f"dws_lake.{ds_id}_dws_profile",
        "ads_summary": f"ads_lake.{ds_id}_ads_summary",
        "ads_quality": f"ads_lake.{ds_id}_ads_column_quality",
        "ads_top": f"ads_lake.{ds_id}_ads_top_values",
        # 出图用的聚合表：先把长表透视成一行一条记录，再按时间/维度/分布切
        "rowid": f"dwd_lake.{ds_id}_rowid",
        "wide": f"ads_lake.{ds_id}_wide",
        "stats": f"ads_lake.{ds_id}_measure_stats",
        "buckets": f"ads_lake.{ds_id}_measure_buckets",
        "trend": f"ads_lake.{ds_id}_ads_trend",
        "group": f"ads_lake.{ds_id}_ads_group",
        "hist": f"ads_lake.{ds_id}_ads_hist",
        "pair": f"ads_lake.{ds_id}_ads_pair",
    }


# —— 列角色：哪列是时间、哪列能当度量、哪列能当维度 ——
AMOUNT_HINTS = ("金额", "收入", "支出", "费用", "成本", "销售额", "销量", "数量", "产量", "薪资",
                "工资", "价格", "总额", "余额", "利润",
                "发文", "论文", "成果", "引用", "被引", "影响因子", "成绩", "分数", "评分",
                "增长率", "增速", "同比", "环比", "投资", "消费", "出口", "进口", "人口", "就业", "指数",
                "订单", "客单价", "库存", "退款", "转化", "访客",
                "良率", "合格率", "不良率", "缺陷", "不良", "废品", "故障", "停机", "能耗",
                "温度", "压力", "转速", "时长",
                "就诊", "入院", "检查", "年龄", "血压", "收缩压", "舒张压", "血糖", "检验", "指标值",
                "人数", "在编", "入职", "离职", "薪酬", "绩效", "工龄", "出勤", "加班",
                "amount", "price", "cost", "revenue", "sales", "qty", "total", "value", "score", "count",
                "citation", "gdp", "cpi", "order", "yield", "defect", "bmi", "salary", "performance")
TIME_HINTS = ("日期", "时间", "月份", "年月", "年度", "年份", "季度", "月度", "学期", "周",
              "date", "time", "month", "year", "period", "quarter", "week")
DIM_HINTS = ("科目", "类别", "分类", "类型", "部门", "地区", "城市", "渠道", "科室", "职位",
             "学科", "专业", "研究方向", "领域", "机构", "作者", "期刊", "班级", "年级",
             "国家", "省份", "行业", "产业", "指标",
             "品类", "商品", "产品", "店铺", "平台", "品牌", "仓库", "支付方式",
             "设备", "产线", "班组", "班次", "工序", "缺陷", "车间",
             "疾病", "病种", "医生", "病区", "性别", "年龄段",
             "岗位", "职级", "学历", "离职原因",
             "项目", "客户", "状态", "category", "type", "dept", "region", "city",
             "channel", "product", "account", "status", "field", "institution", "author", "journal",
             "industry", "machine", "line", "shift", "disease", "doctor", "position", "level")


def _hint_score(name: str, hints: tuple[str, ...]) -> int:
    """列名命中业务关键词越靠前，分数越高；没命中为 0。"""
    low = name.lower()
    for rank, keyword in enumerate(hints):
        if keyword in low:
            return len(hints) - rank
    return 0


def _roles(meta: dict) -> dict:
    """从列画像里挑出出图需要的三组列。

    time   —— 时间列，优先列名带日期/月份字样的
    measure—— 度量列，优先金额/数量类，最多 4 个
    dim    —— 维度列，文本且唯一值 2~200 个，优先科目/部门/地区类，最多 3 个
    """
    columns = list(meta.get("columns") or [])
    types = list(meta.get("column_types") or [])
    distinct = list(meta.get("column_distinct") or []) or [len(meta.get("rows") or 0)] * len(columns)

    times = [c for c, t in zip(columns, types) if t == "date"]
    times.sort(key=lambda c: -_hint_score(c, TIME_HINTS))

    measures = [c for c, t in zip(columns, types) if t == "numeric"]
    measures.sort(key=lambda c: -_hint_score(c, AMOUNT_HINTS))

    dims = []
    for col, kind, card in zip(columns, types, distinct):
        if kind != "text" or col == ingest.SOURCE_COLUMN:
            continue
        if 2 <= card <= 200:
            dims.append(col)
    dims.sort(key=lambda c: -_hint_score(c, DIM_HINTS))

    return {"time": times[:1], "measure": measures[:4], "dim": dims[:3]}


def _sql_ods(meta: dict) -> str:
    cols = ",\n  ".join(f"c{i + 1} string" for i in range(len(meta["columns"])))
    t = _table_names(meta["id"])["ods"]
    location = f"{HDFS_URI}{HDFS_ROOT}/{meta['id']}/ods"
    return f"""CREATE DATABASE IF NOT EXISTS ods_lake;
DROP TABLE IF EXISTS {t};
CREATE EXTERNAL TABLE {t} (
  {cols}
)
ROW FORMAT SERDE 'org.apache.hadoop.hive.serde2.OpenCSVSerde'
WITH SERDEPROPERTIES ('separatorChar'=',', 'quoteChar'='"', 'escapeChar'='\\\\')
STORED AS TEXTFILE
LOCATION '{location}';
SELECT COUNT(*) AS ods_rows FROM {t};
"""


def _date_expr(raw: str) -> str:
    """把五花八门的时间写法统一成 date 类型。

    只认 yyyy-MM-dd 会把 2024-01 / 2024Q3 / 2024年5月 全判空，趋势图就没数据了。

    **不要用 to_date(x, '格式串')**：本机 spark.sql.legacy.timeParserPolicy 是
    EXCEPTION，带格式串的解析遇到 '2016/11/9'（月份或日期只有一位）会直接抛
    DateTimeParseException 把整个作业打挂，而不是返回 NULL —— COALESCE 里逐个试
    的前提（失败得 NULL）在这个配置下不成立。

    所以这里统一改成「先用 RLIKE 认出来，再把分隔符和补零处理好，拼成 yyyy-MM-dd，
    最后交给不带格式串的 to_date」：不带格式串时解析不了只返回 NULL，永远不抛。
    """
    t = f"trim({raw})"
    # 2016/11/9、2016.11.09、2016-11-9 10:23:00 → 2016-11-09
    ymd = (
        f"CASE WHEN {t} RLIKE '^[0-9]{{4}}[/.-][0-9]{{1,2}}[/.-][0-9]{{1,2}}([ T].*)?$' THEN "
        f"to_date(concat_ws('-', substr({t}, 1, 4),"
        f" lpad(regexp_extract({t}, '[/.-]([0-9]{{1,2}})[/.-]', 1), 2, '0'),"
        f" lpad(regexp_extract({t}, '[/.-]([0-9]{{1,2}})(?:[ T]|$)', 1), 2, '0'))) END"
    )
    # 20161109 → 2016-11-09（不带分隔符时 Spark 的 to_date 认不出来）
    compact = (
        f"CASE WHEN {t} RLIKE '^[0-9]{{8}}$' THEN to_date(concat(substr({t},1,4), '-',"
        f" substr({t},5,2), '-', substr({t},7,2))) END"
    )
    # 2016/11、2016.11 → 2016-11-01
    slash_ym = (
        f"CASE WHEN {t} RLIKE '^[0-9]{{4}}[/.][0-9]{{1,2}}$' THEN "
        f"to_date(concat(substr({t},1,4), '-',"
        f" lpad(regexp_extract({t}, '[/.]([0-9]{{1,2}})$', 1), 2, '0'), '-01')) END"
    )
    quarter = (
        f"CASE WHEN {t} RLIKE '^[0-9]{{4}}[Qq][1-4]$' THEN to_date(concat(substr({t},1,4), '-',"
        f" lpad(cast((cast(substr({t},6,1) as int)-1)*3+1 as string), 2, '0'), '-01')) END"
    )
    cn_month = (
        f"CASE WHEN {t} RLIKE '^[0-9]{{4}}年[0-9]{{1,2}}月' THEN to_date(concat(substr({t},1,4), '-',"
        f" lpad(regexp_extract({t}, '年([0-9]{{1,2}})月', 1), 2, '0'), '-01')) END"
    )
    # 兜底交给原生解析：2016 / 2016-11 / 2016-11-09 / 2016-11-09 10:23:00 都认
    plain = f"to_date({t})"
    return "COALESCE(" + ", ".join([ymd, compact, slash_ym, quarter, cn_month, plain]) + ")"


def _sql_dwd(meta: dict) -> str:
    t = _table_names(meta["id"])
    stack_args = []
    for i, name in enumerate(meta["columns"], start=1):
        stack_args.append(f"{i}, {_q(name)}, c{i}")
    stack = ", ".join(stack_args)
    n = len(meta["columns"])

    numeric_cols = [c for c, t in zip(meta["columns"], meta["column_types"]) if t == "numeric"]
    date_cols = [c for c, t in zip(meta["columns"], meta["column_types"]) if t == "date"]
    branches = []
    if numeric_cols:
        cols = ", ".join(_q(c) for c in numeric_cols)
        branches.append(
            f"WHEN s.col_name IN ({cols}) THEN (trim(s.raw_value) <> '' "
            "AND CAST(trim(s.raw_value) AS DOUBLE) IS NULL)"
        )
    if date_cols:
        cols = ", ".join(_q(c) for c in date_cols)
        branches.append(
            f"WHEN s.col_name IN ({cols}) THEN (trim(s.raw_value) <> '' "
            f"AND {_date_expr('s.raw_value')} IS NULL)"
        )
    cast_failed_expr = ("CASE " + " ".join(branches) + " ELSE false END") if branches else "false"

    # 日期只解析 date 类型的列。数值列里 2016 这种四位数会被 to_date 当成「年份 2016」，
    # 结果是 date_count 虚高、ADS 的质量判定还会把数值列误判成日期列；
    # 更直接的是宽表要白算几十万格用不上的解析。
    if date_cols:
        cols = ", ".join(_q(c) for c in date_cols)
        date_value_expr = f"CASE WHEN s.col_name IN ({cols}) THEN {_date_expr('s.raw_value')} END"
    else:
        date_value_expr = "CAST(NULL AS DATE)"

    return f"""CREATE DATABASE IF NOT EXISTS dwd_lake;
DROP TABLE IF EXISTS {t['dwd']};
CREATE TABLE {t['dwd']} (
  row_id string,
  column_index int,
  column_name string,
  raw_value string,
  numeric_value double,
  date_value date,
  is_blank boolean,
  cast_failed boolean
) STORED AS ORC;

DROP TABLE IF EXISTS {t['rowid']};
CREATE TABLE {t['rowid']} STORED AS ORC AS
SELECT monotonically_increasing_id() AS rid, {", ".join(f"c{i + 1}" for i in range(n))}
FROM {t['ods']};

INSERT OVERWRITE TABLE {t['dwd']}
SELECT
  CAST(src.rid AS STRING) AS row_id,
  s.col_idx AS column_index,
  s.col_name AS column_name,
  s.raw_value AS raw_value,
  CAST(trim(s.raw_value) AS DOUBLE) AS numeric_value,
  {date_value_expr} AS date_value,
  (s.raw_value IS NULL OR trim(s.raw_value) = '') AS is_blank,
  {cast_failed_expr} AS cast_failed
FROM {t['rowid']} src
LATERAL VIEW stack({n}, {stack}) s AS col_idx, col_name, raw_value;
"""


def _sql_dws(meta: dict) -> str:
    t = _table_names(meta["id"])
    return f"""CREATE DATABASE IF NOT EXISTS dws_lake;
DROP TABLE IF EXISTS {t['dws']};
CREATE TABLE {t['dws']} (
  column_index int,
  column_name string,
  total_rows bigint,
  blank_rows bigint,
  distinct_values bigint,
  numeric_count bigint,
  date_count bigint,
  cast_failed_rows bigint,
  min_value double,
  max_value double,
  avg_value double
) STORED AS ORC;

INSERT OVERWRITE TABLE {t['dws']}
SELECT
  column_index,
  max(column_name) AS column_name,
  COUNT(*) AS total_rows,
  SUM(CASE WHEN is_blank THEN 1 ELSE 0 END) AS blank_rows,
  COUNT(DISTINCT CASE WHEN is_blank THEN NULL ELSE raw_value END) AS distinct_values,
  COUNT(numeric_value) AS numeric_count,
  COUNT(date_value) AS date_count,
  SUM(CASE WHEN cast_failed THEN 1 ELSE 0 END) AS cast_failed_rows,
  MIN(numeric_value) AS min_value,
  MAX(numeric_value) AS max_value,
  AVG(numeric_value) AS avg_value
FROM {t['dwd']}
GROUP BY column_index;
"""


def _sql_ads(meta: dict) -> str:
    t = _table_names(meta["id"])
    return f"""CREATE DATABASE IF NOT EXISTS ads_lake;
DROP TABLE IF EXISTS {t['ads_summary']};
CREATE TABLE {t['ads_summary']} (
  dataset_id string,
  dataset_name string,
  total_rows bigint,
  total_columns bigint,
  numeric_columns bigint,
  date_columns bigint,
  blank_cells bigint,
  cast_failed_cells bigint,
  generated_at string
) STORED AS ORC;

INSERT OVERWRITE TABLE {t['ads_summary']}
SELECT
  {_q(meta['id'])} AS dataset_id,
  {_q(meta['name'])} AS dataset_name,
  MAX(total_rows) AS total_rows,
  COUNT(*) AS total_columns,
  SUM(CASE WHEN numeric_count > 0 THEN 1 ELSE 0 END) AS numeric_columns,
  SUM(CASE WHEN date_count > 0 THEN 1 ELSE 0 END) AS date_columns,
  SUM(blank_rows) AS blank_cells,
  SUM(cast_failed_rows) AS cast_failed_cells,
  date_format(current_timestamp(), 'yyyy-MM-dd HH:mm:ss') AS generated_at
FROM {t['dws']};

DROP TABLE IF EXISTS {t['ads_quality']};
CREATE TABLE {t['ads_quality']} (
  column_index int,
  column_name string,
  value_type string,
  total_rows bigint,
  blank_rows bigint,
  blank_rate double,
  cast_failed_rows bigint,
  distinct_values bigint,
  min_value double,
  max_value double,
  avg_value double
) STORED AS ORC;

INSERT OVERWRITE TABLE {t['ads_quality']}
SELECT
  column_index,
  column_name,
  CASE
    WHEN numeric_count >= total_rows - blank_rows AND numeric_count > 0 THEN 'numeric'
    WHEN date_count >= total_rows - blank_rows AND date_count > 0 THEN 'date'
    ELSE 'text'
  END AS value_type,
  total_rows,
  blank_rows,
  ROUND(blank_rows / total_rows, 4) AS blank_rate,
  cast_failed_rows,
  distinct_values,
  min_value,
  max_value,
  avg_value
FROM {t['dws']};

DROP TABLE IF EXISTS {t['ads_top']};
CREATE TABLE {t['ads_top']} (
  column_name string,
  raw_value string,
  cnt bigint
) STORED AS ORC;

INSERT OVERWRITE TABLE {t['ads_top']}
SELECT column_name, raw_value, cnt FROM (
  SELECT
    column_name,
    raw_value,
    COUNT(*) AS cnt,
    row_number() OVER (PARTITION BY column_name ORDER BY COUNT(*) DESC) AS rn
  FROM {t['dwd']}
  WHERE NOT is_blank
  GROUP BY column_name, raw_value
) ranked WHERE rn <= 8;
""" + _chart_layers(meta)


# —— 出图用的聚合层：宽表 → 时间/维度/分布/相关 四张 ADS ——
PERIOD_EXPR = {
    "year": "date_format(t, 'yyyy')",
    "quarter": "concat(date_format(t, 'yyyy'), '-Q', quarter(t))",
    "month": "date_format(t, 'yyyy-MM')",
    "day": "date_format(t, 'yyyy-MM-dd')",
}


def _sql_wide(meta: dict) -> str:
    """把 DWD 长表按 row_id 透视成一行一条记录，后面所有聚合都读它。"""
    t = _table_names(meta["id"])
    roles = _roles(meta)
    picks = []
    if roles["time"]:
        picks.append(f"max(CASE WHEN column_name = {_q(roles['time'][0])} THEN date_value END) AS t")
    for i, col in enumerate(roles["measure"], 1):
        picks.append(f"max(CASE WHEN column_name = {_q(col)} THEN numeric_value END) AS m{i}")
    for i, col in enumerate(roles["dim"], 1):
        picks.append(f"max(CASE WHEN column_name = {_q(col)} THEN raw_value END) AS d{i}")
    if not picks:
        return f"DROP TABLE IF EXISTS {t['wide']};\n"
    return f"""DROP TABLE IF EXISTS {t['wide']};
CREATE TABLE {t['wide']} STORED AS ORC AS
SELECT row_id, {', '.join(picks)}
FROM {t['dwd']}
GROUP BY row_id;
"""


def _sql_trend(meta: dict) -> str:
    """四种粒度各算一遍，出图时按数据跨度挑合适的那一档。"""
    t = _table_names(meta["id"])
    roles = _roles(meta)
    head = f"""DROP TABLE IF EXISTS {t['trend']};
CREATE TABLE {t['trend']} (
  time_col string, granularity string, period string,
  measure_col string, agg string, val double
) STORED AS ORC;
"""
    if not roles["time"]:
        return head
    col = roles["time"][0]
    parts = []
    for gran, expr in PERIOD_EXPR.items():
        parts.append(
            f"SELECT {_q(col)}, '{gran}', {expr}, '记录数', 'count', CAST(COUNT(*) AS DOUBLE) "
            f"FROM {t['wide']} WHERE t IS NOT NULL GROUP BY {expr}"
        )
        for i, measure in enumerate(roles["measure"], 1):
            parts.append(
                f"SELECT {_q(col)}, '{gran}', {expr}, {_q(measure)}, 'sum', SUM(m{i}) "
                f"FROM {t['wide']} WHERE t IS NOT NULL GROUP BY {expr}"
            )
    return head + f"INSERT OVERWRITE TABLE {t['trend']}\n" + "\nUNION ALL\n".join(parts) + ";\n"


def _sql_group(meta: dict) -> str:
    """每个维度列 × 每个度量列做一次分组聚合。"""
    t = _table_names(meta["id"])
    roles = _roles(meta)
    head = f"""DROP TABLE IF EXISTS {t['group']};
CREATE TABLE {t['group']} (
  dim_col string, measure_col string, dim_value string, agg string, val double
) STORED AS ORC;
"""
    parts = []
    for i, dim in enumerate(roles["dim"], 1):
        where = f"WHERE d{i} IS NOT NULL AND trim(d{i}) <> ''"
        parts.append(
            f"SELECT {_q(dim)}, '记录数', d{i}, 'count', CAST(COUNT(*) AS DOUBLE) "
            f"FROM {t['wide']} {where} GROUP BY d{i}"
        )
        for j, measure in enumerate(roles["measure"], 1):
            parts.append(
                f"SELECT {_q(dim)}, {_q(measure)}, d{i}, 'sum', SUM(m{j}) "
                f"FROM {t['wide']} {where} GROUP BY d{i}"
            )
    if not parts:
        return head
    return head + f"INSERT OVERWRITE TABLE {t['group']}\n" + "\nUNION ALL\n".join(parts) + ";\n"


def _sql_hist(meta: dict) -> str:
    """数值列的分位与等宽直方。

    分位落在 measure_stats（一行一列，箱线图直接读），直方落在 ads_hist。
    两条语句各自独立 —— 实测把分位行和直方行拼成一条多分支 UNION 写入时，
    Spark 的 job 会一直挂着不结束，拆开就没事。
    """
    t = _table_names(meta["id"])
    roles = _roles(meta)
    head = f"""DROP TABLE IF EXISTS {t['hist']};
CREATE TABLE {t['hist']} (
  col_name string, idx int, lo double, hi double, cnt double
) STORED AS ORC;
DROP TABLE IF EXISTS {t['stats']};
DROP TABLE IF EXISTS {t['buckets']};
"""
    if not roles["measure"]:
        # 没有数值列也留一张空表，出图侧按空数据跳过
        return head + f"""CREATE TABLE {t['stats']} (
  col_name string, lo double, p25 double, p50 double, p75 double, hi double, cnt double
) STORED AS ORC;
"""

    stats_parts = []
    bucket_parts = []
    for i, col in enumerate(roles["measure"], 1):
        stats_parts.append(
            f"SELECT {_q(col)} AS col_name, MIN(m{i}) AS lo, MAX(m{i}) AS hi, "
            f"percentile_approx(m{i}, 0.25) AS p25, percentile_approx(m{i}, 0.5) AS p50, "
            f"percentile_approx(m{i}, 0.75) AS p75, CAST(COUNT(m{i}) AS DOUBLE) AS cnt "
            f"FROM {t['wide']}"
        )
        bucket_parts.append(
            f"SELECT {_q(col)} AS col_name, "
            f"CAST(LEAST(9, GREATEST(0, FLOOR((m{i} - s.lo) / ((s.hi - s.lo) / 10.0 + 1e-9)))) AS INT) AS idx "
            f"FROM {t['wide']} w CROSS JOIN {t['stats']} s "
            f"WHERE s.col_name = {_q(col)} AND w.m{i} IS NOT NULL"
        )

    sql = head + (
        f"CREATE TABLE {t['stats']} STORED AS ORC AS\n" + "\nUNION ALL\n".join(stats_parts) + ";\n"
    )
    sql += (
        f"CREATE TABLE {t['buckets']} STORED AS ORC AS\n" + "\nUNION ALL\n".join(bucket_parts) + ";\n"
    )
    sql += f"""INSERT OVERWRITE TABLE {t['hist']}
SELECT b.col_name, b.idx,
       CAST(s.lo + b.idx * (s.hi - s.lo) / 10.0 AS DOUBLE) AS lo,
       CAST(s.lo + (b.idx + 1) * (s.hi - s.lo) / 10.0 AS DOUBLE) AS hi,
       CAST(COUNT(*) AS DOUBLE) AS cnt
FROM {t['buckets']} b JOIN {t['stats']} s ON s.col_name = b.col_name
GROUP BY b.col_name, b.idx, s.lo, s.hi;
"""
    return sql


def _sql_pair(meta: dict) -> str:
    """数值列两两相关系数 + 两个维度列的交叉值。"""
    t = _table_names(meta["id"])
    roles = _roles(meta)
    head = f"""DROP TABLE IF EXISTS {t['pair']};
CREATE TABLE {t['pair']} (
  kind string, col_a string, col_b string, a_value string, b_value string, val double
) STORED AS ORC;
"""
    parts = []
    measures = roles["measure"]
    for i in range(len(measures)):
        for j in range(i + 1, len(measures)):
            parts.append(
                f"SELECT 'corr', {_q(measures[i])}, {_q(measures[j])}, CAST(NULL AS STRING), "
                f"CAST(NULL AS STRING), CORR(m{i + 1}, m{j + 1}) FROM {t['wide']}"
            )
    dims = roles["dim"]
    if len(dims) >= 2 and measures:
        parts.append(
            f"SELECT 'cross', {_q(dims[0])}, {_q(dims[1])}, d1, d2, CAST(SUM(m1) AS DOUBLE) "
            f"FROM {t['wide']} WHERE d1 IS NOT NULL AND d2 IS NOT NULL "
            f"AND trim(d1) <> '' AND trim(d2) <> '' GROUP BY d1, d2"
        )
    if not parts:
        return head
    return head + f"INSERT OVERWRITE TABLE {t['pair']}\n" + "\nUNION ALL\n".join(parts) + ";\n"


def _chart_layers(meta: dict) -> str:
    return _sql_wide(meta) + _sql_trend(meta) + _sql_group(meta) + _sql_hist(meta) + _sql_pair(meta)


# —— 执行 ——
def _set_layer(meta: dict, job: dict, layer: str, status: str, message: str = "") -> None:
    meta["layers"][layer] = status
    job["layer_status"][layer] = status
    job["stage"] = layer
    job["stage_name"] = LAYER_NAMES[layer]
    if message:
        job["message"] = message
    job["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_meta(meta)
    # 成功的层不单独记：dataset.json 的 layers 里已经有，六条「XX 完成」只会把时间线刷满。
    # 只有失败才值得单独立一条 ——「哪一层挂了」必须精确到层，这个信息别处没有。
    if status == "failed":
        record_event("pipeline", dataset_id=meta["id"], stage=layer, status="failed",
                     payload={"stage_name": LAYER_NAMES[layer], "message": message})


def _run_sql(sql_path: Path, meta: dict, job: dict) -> str:
    """跑一份 SQL；WSL 里的服务被系统回收时自动拉起再重试一次。"""
    try:
        return spark_sql_file(sql_path)
    except Exception:
        job["message"] = "集群连接中断，正在重新拉起服务并重试…"
        cluster.ensure_ready(on_log=lambda text: job.update(message=text))
        return spark_sql_file(sql_path)


def _run(meta: dict, job: dict) -> None:
    ds_id = meta["id"]
    ddir = _dir(ds_id)
    tables = _table_names(ds_id)
    meta["tables"] = tables
    started = time.time()

    try:
        # 0) 集群没起来就先拉起来（WSL 里的进程可能被系统回收）
        _set_layer(meta, job, "hdfs", "running", "正在检查集群状态")
        cluster.ensure_ready(on_log=lambda text: job.update(message=text))

        # 1) 上传到 HDFS（WSL 直接读 /mnt 路径，零拷贝）
        _set_layer(meta, job, "hdfs", "running", "正在写入 HDFS")
        hdfs_dir = f"{HDFS_ROOT}/{ds_id}/ods"
        hdfs_mkdir(hdfs_dir)
        hdfs_put(meta.get("data_csv") or meta["csv"], f"{hdfs_dir}/data.csv")
        size = hdfs_size(f"{hdfs_dir}/data.csv")
        if size <= 0:
            raise RuntimeError("HDFS 上的文件大小为 0")
        meta["hdfs_file"] = f"{hdfs_dir}/data.csv"
        meta["hdfs_bytes"] = size
        _set_layer(meta, job, "hdfs", "done", f"已上传 {size} 字节")

        # 2) 四层
        for layer in ("ods", "dwd", "dws", "ads"):
            _set_layer(meta, job, layer, "running", f"执行 {LAYER_NAMES[layer]}")
            sql_path = ddir / f"{layer}.sql"
            builder = {"ods": _sql_ods, "dwd": _sql_dwd, "dws": _sql_dws, "ads": _sql_ads}[layer]
            sql_path.write_text(builder(meta), encoding="utf-8")
            output = _run_sql(sql_path, meta, job)
            if layer == "ods":
                rows = [line.strip() for line in output.splitlines() if line.strip().isdigit()]
                if rows:
                    meta["ods_rows"] = int(rows[-1])
            _set_layer(meta, job, layer, "done", f"{LAYER_NAMES[layer]} 完成")

        meta["status"] = "done"
        job.update(status="done", stage="done", stage_name="全部完成",
                   message="四层处理完成，可以出图了")
    except Exception as exc:  # noqa: BLE001
        meta["status"] = "failed"
        meta["error"] = str(exc)[:2000]
        job.update(status="failed", message="处理失败", error=str(exc)[:2000])
        for layer, state in meta["layers"].items():
            if state in {"pending", "running"}:
                meta["layers"][layer] = "failed"
    finally:
        job["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        save_meta(meta)
        # 这一条要能**独立回答「那一刻状态是什么」**，所以带齐各层结果和关键产出，
        # 而不是留一堆"XX 完成"让后来者去拼。也能用来对比两次处理的差异。
        record_event("pipeline", dataset_id=ds_id, stage="finish",
                     status="ok" if meta.get("status") == "done" else "failed",
                     payload={
                         "layers": dict(meta.get("layers") or {}),
                         "ods_rows": meta.get("ods_rows"),
                         "duration_s": round(time.time() - started, 1),
                         "message": job.get("message") or "",
                         "error": (meta.get("error") or "")[:200],
                     })


def start_job(ds_id: str) -> dict:
    meta = load_meta(ds_id)
    if meta.get("status") == "running":
        raise RuntimeError("这个数据集正在处理中")

    job_id = f"job_{uuid.uuid4().hex[:8]}"
    meta["layers"] = {layer: "pending" for layer in LAYERS}
    meta["status"] = "running"
    meta["error"] = ""
    save_meta(meta)

    job = {
        "job_id": job_id,
        "dataset_id": ds_id,
        "status": "running",
        "stage": "queued",
        "stage_name": "排队中",
        "message": "任务已创建",
        "layer_status": {layer: "pending" for layer in LAYERS},
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "finished_at": "",
        "error": "",
    }
    with _lock:
        _jobs[job_id] = job

    threading.Thread(target=_run, args=(meta, job), daemon=True).start()
    return job


def job_snapshot(job_id: str) -> dict:
    job = _jobs.get(job_id)
    if job:
        return dict(job)
    return {}


# —— 读取 ADS 结果 ——
def preview_dataset(ds_id: str, offset: int = 0, limit: int = 50) -> dict:
    """分页读取清洗后的标准 CSV（merged.csv），让界面可以直接看数据内容。

    只读本地文件，不碰集群，毫秒级返回；merged.csv 比 data.csv 多一列「来源文件」。
    """
    meta = load_meta(ds_id)
    path = Path(meta.get("csv") or "")
    if not path.exists():
        raise KeyError("清洗后的 CSV 文件不存在，请重新上传处理")

    offset = max(0, int(offset))
    limit = min(max(1, int(limit)), 200)
    csv.field_size_limit(16 * 1024 * 1024)
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        columns = next(reader, [])
        rows: list[list[str]] = []
        for index, row in enumerate(reader):
            if index < offset:
                continue
            if len(rows) >= limit:
                break
            # 单元格最长留 500 字，防止个别超长字段把表格撑爆
            rows.append([cell if len(cell) <= 500 else cell[:500] + "…" for cell in row])

    types = list(meta.get("column_types") or [])
    if len(types) < len(columns):  # 合并时追加的「来源文件」列按文本处理
        types += ["text"] * (len(columns) - len(types))
    total = int(meta.get("rows") or 0)
    return {
        "dataset": {"id": meta["id"], "name": meta["name"], "domain": meta.get("domain", "auto")},
        "layer": "csv",
        "table": "merged.csv",
        "columns": columns,
        "column_types": types[: len(columns)],
        "rows": rows,
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(rows) < total,
    }


# 界面上可以逐层翻看的数据表，顺序即展示顺序
LAYER_TABLE_LABELS = (
    ("ods", "ODS · 原始层"),
    ("dwd", "DWD · 明细长表"),
    ("dws", "DWS · 列画像"),
    ("ads_summary", "ADS · 汇总指标"),
    ("ads_quality", "ADS · 字段质量"),
    ("ads_top", "ADS · 高频值 Top"),
    ("trend", "ADS · 趋势聚合"),
    ("group", "ADS · 分组聚合"),
    ("stats", "ADS · 分位数"),
    ("hist", "ADS · 直方图分桶"),
    ("pair", "ADS · 交叉对"),
)


def list_layer_tables(ds_id: str) -> list[dict]:
    """列出这个数据集可供预览的层/表（老数据集没有出图聚合表，自动少几项）。"""
    meta = load_meta(ds_id)
    items = [{"key": "csv", "label": "清洗 CSV（合并结果）", "kind": "file"}]
    tables = meta.get("tables") or {}
    for key, label in LAYER_TABLE_LABELS:
        if key in tables:
            items.append({"key": key, "label": label, "kind": "hive"})
    return items


def preview_table(ds_id: str, key: str = "csv", offset: int = 0, limit: int = 50) -> dict:
    """预览任意一层的数据：csv 读本地文件，其余直接查 Hive 表（LIMIT offset, n）。"""
    if key == "csv":
        return preview_dataset(ds_id, offset, limit)

    meta = load_meta(ds_id)
    tables = meta.get("tables") or {}
    table = tables.get(key)
    if not table:
        raise KeyError("这个数据集没有该层数据表（老数据集需重新处理后才有）")

    offset = max(0, int(offset))
    limit = min(max(1, int(limit)), 200)
    # Spark 的分页语法是 LIMIT n OFFSET m（不支持 MySQL 的 LIMIT offset, n）
    raw = spark_sql_query(f"SELECT * FROM {table} LIMIT {limit} OFFSET {offset};", _dir(ds_id), header=True)
    lines = [line.rstrip("\r") for line in raw.splitlines() if line.strip()]
    columns = lines[0].split("\t") if lines else []
    rows = []
    for line in lines[1:]:
        cells = ["" if cell == "NULL" else cell for cell in line.split("\t")]
        rows.append([cell if len(cell) <= 500 else cell[:500] + "…" for cell in cells])

    if key == "ods":
        # ODS 外部表的列名是 c1..cN，映射回原始列名，界面上才读得懂
        # 注意 meta["columns"] 本身就含「来源文件」列（merge_tables 追加的），不要重复加
        friendly = list(meta.get("columns") or [])
        if len(friendly) == len(columns):
            columns = friendly

    return {
        "dataset": {"id": meta["id"], "name": meta["name"], "domain": meta.get("domain", "auto")},
        "layer": key,
        "table": table,
        "columns": columns,
        "column_types": [],
        "rows": rows,
        "total": None,  # Hive 表不额外跑 COUNT，翻页用 has_more 判断
        "offset": offset,
        "limit": limit,
        "has_more": len(rows) >= limit,
    }


def dataset_detail(ds_id: str) -> dict:
    """会话恢复时用的数据集状态快照（含各层进度与失败原因）。"""
    meta = load_meta(ds_id)
    return {k: meta.get(k) for k in
            ("id", "name", "domain", "rows", "columns", "files", "created_at", "status", "layers", "error")}


# —— 读取 ADS 结果 ——
def fetch_results(ds_id: str) -> dict:
    meta = load_meta(ds_id)
    t = meta.get("tables") or _table_names(ds_id)
    base = f"""SELECT 'SUMMARY';
SELECT dataset_id, dataset_name, total_rows, total_columns, numeric_columns, date_columns, blank_cells, cast_failed_cells, generated_at FROM {t['ads_summary']};
SELECT 'QUALITY';
SELECT column_index, column_name, value_type, total_rows, blank_rows, blank_rate, cast_failed_rows, distinct_values, min_value, max_value, avg_value FROM {t['ads_quality']} ORDER BY column_index;
SELECT 'TOP';
SELECT column_name, raw_value, cnt FROM {t['ads_top']} ORDER BY column_name, cnt DESC;
"""
    extra_keys = ("trend", "group", "stats", "hist", "pair")
    blocks: dict[str, list[list[str]]] = {
        key: [] for key in ("SUMMARY", "QUALITY", "TOP", "TREND", "GROUP", "QUANT", "HIST", "PAIR")
    }
    raw = ""
    if all(key in t for key in extra_keys):
        extra = f"""SELECT 'TREND';
SELECT time_col, granularity, period, measure_col, agg, val FROM {t['trend']} ORDER BY granularity, period;
SELECT 'GROUP';
SELECT dim_col, measure_col, dim_value, agg, val FROM {t['group']};
SELECT 'QUANT';
SELECT col_name, lo, p25, p50, p75, hi, cnt FROM {t['stats']};
SELECT 'HIST';
SELECT col_name, idx, lo, hi, cnt FROM {t['hist']} ORDER BY col_name, idx;
SELECT 'PAIR';
SELECT kind, col_a, col_b, a_value, b_value, val FROM {t['pair']};
"""
        try:
            raw = spark_sql_query(base + extra, _dir(ds_id))
        except Exception:  # noqa: BLE001
            raw = ""  # 聚合表建失败时退回基础结果，别让出图整体挂掉
    if not raw:
        raw = spark_sql_query(base, _dir(ds_id))

    current = None
    for line in raw.splitlines():
        text = line.rstrip("\r")
        if not text.strip():
            continue
        if text.strip() in blocks:
            current = text.strip()
            continue
        if current:
            blocks[current].append(text.split("\t"))
    return blocks
