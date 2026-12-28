"""文件落盘、解析、同类型 CSV 合并、清洗成标准 CSV。

合并规则：按列名并集对齐——列名相同的纵向拼接，缺的列补空，
新出现的列追加到后面，并额外记录每行来自哪个文件。
"""
from __future__ import annotations

import csv
import io
import re
import uuid
from datetime import datetime
from pathlib import Path

# 数据目录
DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
# 上传目录
UPLOAD_DIR = DATA_DIR / "uploads"
# 数据集目录
DATASET_DIR = DATA_DIR / "datasets"

# 允许的文件后缀类型
ALLOWED_EXT = {".csv", ".txt", ".tsv", ".xlsx", ".xls"}
# 文件大小上限
MAX_BYTES = 200 * 1024 * 1024
# 单次处理行数上限
MAX_PREVIEW_ROWS = 200_000  # 单次处理行数上限，防止把 WSL 内存打爆
MAX_COLUMNS = 1000  # 列数上限：每列在 DWD/DWS 都要生成一条 SQL，太宽会跑不完
SOURCE_COLUMN = "来源文件"
# 支持的编码格式
ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "gbk", "latin-1")

# 安全的文件名
def _safe_name(name: str) -> str:
    name = Path(name).name  # 获取文件名，去掉路径
    name = re.sub(r"[^\w.\-\u4e00-\u9fa5]+", "_", name)  # 去掉非法字符
    return name[:80] or "file"  # 截断文件名

# 保存上传文件
def save_upload(filename: str, blob: bytes) -> Path:
    """保存上传文件到 data/uploads/<批次>/ 下。"""
    if len(blob) > MAX_BYTES:
        raise ValueError(f"文件超过 {MAX_BYTES // 1024 // 1024}MB 限制")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValueError(f"不支持的文件类型：{ext or '未知'}")
    batch = UPLOAD_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}"
    batch.mkdir(parents=True, exist_ok=True)
    target = batch / _safe_name(filename)
    target.write_bytes(blob)
    return target


# 解码
def _decode(blob: bytes) -> str:
    for enc in ENCODINGS:
        try:
            return blob.decode(enc)
        except UnicodeDecodeError:
            continue
    return blob.decode("latin-1", "replace")

# 推断分隔符

def _sniff_delimiter(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        first = sample.splitlines()[0] if sample else ""
        return max(",;\t|", key=first.count)

# 读 CSV/TSV/Excel

def read_table(path: Path) -> tuple[list[str], list[list[str]]]:
    """读 CSV/TSV/Excel，返回 (表头, 行)。"""
    ext = path.suffix.lower()
    if ext in {".xlsx", ".xls"}:
        return _read_excel(path)

    text = _decode(path.read_bytes())
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
    sample = text[:8192]
    delimiter = _sniff_delimiter(sample)

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if row and any(cell.strip() for cell in row)]
    if not rows:
        raise ValueError("文件是空的，没读到任何内容")

    header = [_clean_cell(c) or f"列{i + 1}" for i, c in enumerate(rows[0])]
    body = rows[1:]
    if not body:
        raise ValueError("只有表头，没有数据行")
    if len(header) > MAX_COLUMNS:
        raise ValueError(
            f"这份文件有 {len(header)} 列，超过 {MAX_COLUMNS} 列上限。"
            "这么宽的表（常见于 one-hot 编码或提交模板）无法四层建模，请先抽取需要的列。"
        )
    return header, body[:MAX_PREVIEW_ROWS]


# 读 Excel
def _read_excel(path: Path) -> tuple[list[str], list[list[str]]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = []
    for row in ws.iter_rows(values_only=True):
        cells = ["" if v is None else str(v) for v in row]
        if any(c.strip() for c in cells):
            rows.append(cells)
    wb.close()
    if len(rows) < 2:
        raise ValueError("表格里没有数据行")
    header = [_clean_cell(c) or f"列{i + 1}" for i, c in enumerate(rows[0])]
    if len(header) > MAX_COLUMNS:
        raise ValueError(
            f"这张表有 {len(header)} 列，超过 {MAX_COLUMNS} 列上限。"
            "这么宽的表无法四层建模，请先抽取需要的列。"
        )
    return header, rows[1:MAX_PREVIEW_ROWS + 1]

# 清理单元格内容

def _clean_cell(value: str) -> str:
    """去掉换行与首尾空白，单元格内换行压成空格。"""
    text = (value or "").replace("\r", " ").replace("\n", " ")
    return text.strip()
# 合并表格

def merge_tables(tables: list[tuple[str, list[str], list[list[str]]]]) -> tuple[list[str], list[list[str]]]:
    """按列名并集合并：tables 里每项是 (文件名, 表头, 行)。"""
    columns: list[str] = []
    for _, header, _ in tables:
        for name in header:
            if name not in columns:
                columns.append(name)
    columns.append(SOURCE_COLUMN)

    merged: list[list[str]] = []
    for filename, header, rows in tables:
        index = {name: i for i, name in enumerate(header)}
        for row in rows:
            merged.append([_clean_cell(row[index[c]]) if c in index and index[c] < len(row) else ""
                           for c in columns[:-1]] + [filename])
    return columns, merged

# 写标准 CSV
def write_standard_csv(path: Path, header: list[str], rows: list[list[str]]) -> Path:
    """写成 UTF-8 无 BOM、逗号分隔、LF 结尾的标准 CSV（带表头，便于人工查看）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter=",", quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return path

# 写数据 CSV

def write_data_csv(path: Path, rows: list[list[str]]) -> Path:
    """只写数据行（不带表头），给 Hive 外部表读取用，避免表头被当成一行数据。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter=",", quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
        writer.writerows(rows)
    return path

# 正则表达式匹配：数值列识别放宽
_NUMERIC = re.compile(r"^-?\d+(\.\d+)?$")
# 时间列识别放宽：真实数据里 2024-01、2024Q3、2024年5月 都很常见，
# 只认 yyyy-MM-dd 会让这些列被判成文本，趋势图就永远出不来。
_DATE_PATTERNS = (
    re.compile(r"^\d{4}-\d{1,2}-\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2})?)?$"),
    re.compile(r"^\d{4}/\d{1,2}/\d{1,2}$"),
    re.compile(r"^\d{4}\.\d{1,2}\.\d{1,2}$"),
    re.compile(r"^\d{4}-\d{1,2}$"),
    re.compile(r"^\d{4}/\d{1,2}$"),
    re.compile(r"^\d{4}年\d{1,2}月(\d{1,2}日)?$"),
    re.compile(r"^\d{4}[Qq][1-4]$"),
    re.compile(r"^\d{4}$"),
)

# 判断是否似似日期
def looks_like_date(value: str) -> bool:
    return any(p.match(value) for p in _DATE_PATTERNS)

# 粗略推断每列类型
def infer_types(header: list[str], rows: list[list[str]]) -> list[str]:
    """粗略推断每列类型：numeric / date / text。"""
    types = []
    for i in range(len(header)):
        values = [r[i].strip() for r in rows[:500] if i < len(r) and r[i].strip()]
        if not values:
            types.append("text")
            continue
        numeric = sum(1 for v in values if _NUMERIC.match(v))
        dates = sum(1 for v in values if looks_like_date(v))
        if numeric >= len(values) * 0.95:
            types.append("numeric")
        elif dates >= len(values) * 0.95:
            types.append("date")
        else:
            types.append("text")
    return types

# 估算每列唯一值数量
def column_distinct(header: list[str], rows: list[list[str]], limit: int = 500) -> list[int]:
    """估算每列唯一值数量（取前 500 行），用来挑"维度列"。

    唯一值太多的文本列（订单号、备注）画成构成图没有意义，太少（全一样）也没信息，
    所以出图前要按基数筛一遍。
    """
    sample = rows[:limit]
    return [
        len({r[i].strip() for r in sample if i < len(r) and r[i].strip()})
        for i in range(len(header))
    ]
