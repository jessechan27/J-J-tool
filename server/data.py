"""讀檔、型態標準化、資料集儲存。"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import uuid

import numpy as np
import pandas as pd

from .core import AnalysisError, MISSING_TOKENS, col_meta, parse_numeric, to_jsonable
from .quality import detect_sentinels

ENCODINGS = ["utf-8-sig", "utf-8", "cp950", "big5hkscs", "gb18030", "shift_jis", "latin1"]
DELIM_LABEL = {",": "逗號 (,)", "\t": "Tab", ";": "分號 (;)", "|": "直線 (|)", " ": "空白"}

PROTECT_RE = re.compile(
    r"(^|[_\s.\-])(time|times|duration|survival|surv|os|pfs|dfs|efs|rfs|follow|followup|futime|fu|"
    r"event|events|status|death|dead|died|censor|censored|outcome|response|label|target|y|"
    r"結果|事件|死亡|存活|追蹤|復發|relapse|recur|recurrence)($|[_\s.\-]|\d)",
    re.IGNORECASE,
)


class Dataset:
    def __init__(self, name: str, raw: pd.DataFrame, meta: dict):
        self.id = uuid.uuid4().hex[:12]
        self.name = name
        self.raw = raw
        self.clean: pd.DataFrame | None = None
        self.meta = meta
        self.clean_report: dict | None = None
        self.derived: dict[str, dict] = {}  # 衍生變數名稱 → 切分規則（source, cuts, labels, method…）

    def frame(self, version: str | None) -> pd.DataFrame:
        if version == "clean":
            if self.clean is None:
                raise AnalysisError("尚未產生清理後資料，請先到第3部執行清理，或改用原始資料。")
            return self.clean
        return self.raw

    def _sentinel_counts(self) -> dict:
        """-999 / 9999 等數值缺失代碼的個數（第3部自訂模式的欄位清單會把它們算進缺失數）。
        只是顯示用：算不出來就回傳空的，絕不能因此讓上傳失敗。"""
        try:
            base = self.raw.drop(columns=[c for c in self.derived if c in self.raw.columns])
            return {str(c): int(sum(v.values())) for c, v in detect_sentinels(base).items()}
        except Exception:
            return {}

    def info(self) -> dict:
        def part(df):
            return {"n_rows": int(len(df)), "n_cols": int(df.shape[1]),
                    "n_missing": int(df.isna().sum().sum()), "columns": col_meta(df)}
        prev = self.raw.head(15)
        return to_jsonable({
            "id": self.id, "name": self.name,
            "encoding": self.meta.get("encoding"), "delimiter_label": self.meta.get("delimiter_label"),
            "read_notes": self.meta.get("notes", []),
            "raw": part(self.raw),
            "clean": part(self.clean) if self.clean is not None else None,
            "has_clean": self.clean is not None,
            "preview": {"columns": [str(c) for c in prev.columns],
                        "rows": [[_cell(v) for v in r] for r in prev.itertuples(index=False)]},
            "suggested_protected": [c for c in self.raw.columns if PROTECT_RE.search(str(c)) and c not in self.derived],
            "sentinels": self._sentinel_counts(),
            "derived": [{"name": k, "source": v["source"], "method": v.get("method_label", v.get("method")),
                         "labels": v["labels"]} for k, v in self.derived.items()],
        })


def _cell(v):
    if v is None:
        return None
    if isinstance(v, float):
        if np.isnan(v):
            return None
        if v.is_integer():
            return int(v)
        return round(v, 6)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return _cell(float(v))
    if isinstance(v, pd.Timestamp):
        return v.strftime("%Y-%m-%d")
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return str(v)


STORE: dict[str, Dataset] = {}
CURRENT: dict[str, str | None] = {"id": None}


def get_ds(ds_id: str | None) -> Dataset:
    if not ds_id or ds_id not in STORE:
        raise AnalysisError("找不到資料集，請重新上傳。（伺服器重新啟動後需重新上傳）")
    return STORE[ds_id]


def register(ds: Dataset) -> Dataset:
    STORE.clear()  # 本機單人使用：只保留最新一份，節省記憶體
    STORE[ds.id] = ds
    CURRENT["id"] = ds.id
    return ds


# ------------------------------------------------------------------ 讀檔
def _decode(content: bytes) -> tuple[str, str]:
    for enc in ENCODINGS:
        try:
            return content.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return content.decode("latin1", errors="replace"), "latin1"


def _sniff(text: str, ext: str) -> str:
    if ext == ".tsv":
        return "\t"
    sample = "\n".join(text.splitlines()[:50])
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
    except csv.Error:
        counts = {d: sample.count(d) for d in [",", "\t", ";", "|"]}
        best = max(counts, key=counts.get)
        return best if counts[best] > 0 else ","


def read_upload(filename: str, content: bytes) -> Dataset:
    df, meta = read_frame(filename, content)
    raw, std_meta = standardize(df)
    meta.update(std_meta)
    return register(Dataset(os.path.basename(filename), raw, meta))


def read_frame(filename: str, content: bytes) -> tuple[pd.DataFrame, dict]:
    """只讀檔（偵測編碼、分隔符號、工作表），不做型態判讀；欄名已整理。值多為字串（Excel 為原始物件）。"""
    if not content:
        raise AnalysisError(f"「{filename}」是空的")
    ext = os.path.splitext(filename.lower())[1]
    meta: dict = {"notes": []}
    if ext in (".xlsx", ".xlsm", ".xls"):
        try:
            book = pd.read_excel(io.BytesIO(content), sheet_name=None, dtype=object)
        except Exception as e:  # noqa: BLE001
            raise AnalysisError(f"無法讀取 Excel：{e}")
        sheets = [k for k, v in book.items() if v.shape[0] > 0]
        if not sheets:
            raise AnalysisError("Excel 檔案沒有資料")
        df = book[sheets[0]]
        meta.update(encoding="Excel", delimiter_label=f"工作表：{sheets[0]}")
        if len(sheets) > 1:
            meta["notes"].append(f"檔案有 {len(sheets)} 個工作表，已讀取第一個「{sheets[0]}」。")
    elif ext == ".json":
        text, enc = _decode(content)
        try:
            obj = json.loads(text)
            df = pd.DataFrame(obj if isinstance(obj, list) else obj.get("data", obj))
        except Exception as e:  # noqa: BLE001
            raise AnalysisError(f"無法讀取 JSON：{e}")
        df = df.astype(object)
        meta.update(encoding=enc, delimiter_label="JSON")
    else:
        text, enc = _decode(content)
        delim = _sniff(text, ext)
        try:
            df = pd.read_csv(io.StringIO(text), sep=delim, dtype=str, keep_default_na=False,
                             na_values=[], skipinitialspace=True, engine="python")
        except Exception as e:  # noqa: BLE001
            raise AnalysisError(f"無法解析文字檔：{e}")
        meta.update(encoding=enc.upper().replace("CP950", "Big5 (CP950)"), delimiter_label=DELIM_LABEL.get(delim, repr(delim)))
    if df.shape[1] == 0 or df.shape[0] == 0:
        raise AnalysisError(f"「{filename}」讀不到任何資料列，請確認第一列為欄位名稱。")
    return tidy_columns(df), meta


def tidy_columns(df: pd.DataFrame) -> pd.DataFrame:
    """欄名去空白；空白或 Unnamed 欄名 → 欄位_N；重複欄名加 _1、_2。"""
    df = df.copy()
    names, seen = [], {}
    for i, c in enumerate(df.columns):
        n = str(c).strip()
        if n == "" or n.lower().startswith("unnamed:"):
            n = f"欄位_{i + 1}"
        if n in seen:
            seen[n] += 1
            n = f"{n}_{seen[n]}"
        else:
            seen[n] = 0
        names.append(n)
    df.columns = names
    return df


def standardize(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """缺失代碼 → NaN、去空白、型態判讀。回傳 (typed df, meta)。"""
    notes: list[str] = []
    df = tidy_columns(df)

    token_counts: dict[str, dict[str, int]] = {}
    invalid_counts: dict[str, dict] = {}
    detect_limits: dict[str, dict] = {}   # <0.1、>1000 等偵測極限值（已視為缺失）
    fullwidth: dict[str, dict] = {}       # 全形數字 → 半形
    paren_neg: dict[str, dict] = {}       # (5) → -5
    mixed_text: dict[str, dict] = {}      # 多數是數字、但文字太多而整欄當類別
    out = {}
    for c in df.columns:
        s = df[c]
        # 缺失代碼
        if s.dtype == object:
            st = s.map(lambda v: v.strip() if isinstance(v, str) else v)
            low = st.map(lambda v: v.lower() if isinstance(v, str) else v)
            is_tok = low.map(lambda v: isinstance(v, str) and v in MISSING_TOKENS)
            if is_tok.any():
                vc = st[is_tok].map(lambda v: v if v != "" else "(空白)").value_counts()
                token_counts[c] = {str(k): int(v) for k, v in vc.items()}
            st = st.where(~is_tok, np.nan)
            st = st.where(st.notna(), np.nan)
        else:
            st = s
        # 型態判讀
        nn = st.dropna()
        if len(nn) == 0:
            out[c] = pd.Series(np.nan, index=df.index, dtype=float)
            continue
        if pd.api.types.is_numeric_dtype(st):
            out[c] = st.astype(float)
            continue
        num, pinfo = parse_numeric(st)
        n_ok = int(num.notna().sum())
        # 偵測極限值本質上是數值（只是被設限），判斷型態時算「像數字」
        n_like = n_ok + pinfo["dl"]
        if n_like >= 0.9 * len(nn) and n_ok > 0:
            if pinfo["bad"]:
                invalid_counts[c] = {"n": pinfo["bad"], "examples": pinfo["bad_examples"]}
            if pinfo["dl"]:
                detect_limits[c] = {"n": pinfo["dl"], "examples": pinfo["dl_examples"]}
            if pinfo["fullwidth"]:
                fullwidth[c] = {"n": pinfo["fullwidth"], "examples": pinfo["fullwidth_examples"]}
            if pinfo["paren"]:
                paren_neg[c] = {"n": pinfo["paren"], "examples": pinfo["paren_examples"]}
            out[c] = num.astype(float)
            continue
        # 日期
        sample = nn.astype(str).head(200)
        if sample.str.contains(r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}", regex=True).mean() > 0.9:
            dt = pd.to_datetime(st, errors="coerce", format="mixed")
            if dt.notna().sum() >= 0.9 * len(nn):
                out[c] = dt
                continue
        if n_ok >= 3 and n_like >= 0.5 * len(nn):
            txt = st[st.notna() & num.isna()].astype(str)
            mixed_text[c] = {"n_num": n_ok, "n_text": int(len(txt)), "pct_num": round(100 * n_ok / len(nn), 1),
                             "examples": [f"{v}×{k}" for v, k in txt.value_counts().head(5).items()]}
        out[c] = st.map(lambda v: v if not isinstance(v, (int, float, np.integer, np.floating)) or pd.isna(v) else
                        (str(int(v)) if float(v).is_integer() else str(v))).astype(object)
    typed = pd.DataFrame(out, index=df.index)
    # 全空列
    empty_rows = typed.isna().all(axis=1)
    if empty_rows.any():
        notes.append(f"移除 {int(empty_rows.sum())} 列完全空白的列。")
        typed = typed[~empty_rows].reset_index(drop=True)
    n_tok = sum(sum(v.values()) for v in token_counts.values())
    if n_tok:
        notes.append(f"辨識出 {n_tok} 個缺失代碼（空白 / NA / ? 等），已標記為缺失值。")
    for c, info in invalid_counts.items():
        notes.append(f"欄位「{c}」有 {info['n']} 個非數值內容（例：{', '.join(info['examples'])}），已視為缺失值。")
    for c, info in detect_limits.items():
        notes.append(f"欄位「{c}」有 {info['n']} 個偵測極限值（{'、'.join(info['examples'])}），已視為缺失值；"
                     "這不是隨機缺失，處理方式請看第2部資料健檢。")
    for c, info in mixed_text.items():
        notes.append(f"欄位「{c}」有 {info['pct_num']}% 是數字，但另有 {info['n_text']} 個文字"
                     f"（{'、'.join(info['examples'])}），整欄被當成類別變數。")
    for c, info in fullwidth.items():
        notes.append(f"欄位「{c}」有 {info['n']} 個全形數字（{'、'.join(info['examples'])}），已轉為半形數值。")
    for c, info in paren_neg.items():
        notes.append(f"欄位「{c}」有 {info['n']} 個括號數字（{'、'.join(info['examples'])}），已依會計記法轉為負數。")
    return typed, {"notes": notes, "token_counts": token_counts, "invalid_counts": invalid_counts,
                   "detect_limits": detect_limits, "fullwidth": fullwidth, "paren_neg": paren_neg,
                   "mixed_text": mixed_text}


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    buf = io.StringIO()
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_float_dtype(out[c]):
            s = out[c]
            if s.dropna().map(float.is_integer).all():
                out[c] = s.astype("Int64")
    out.to_csv(buf, index=False)
    return ("﻿" + buf.getvalue()).encode("utf-8")


_XL_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xl_value(v):
    """把 pandas / numpy 值轉成 openpyxl 能寫的值；缺失 → 空白。"""
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return int(f) if f.is_integer() and abs(f) < 1e15 else f
    if isinstance(v, pd.Timestamp):
        return v.tz_localize(None).to_pydatetime() if v.tzinfo else v.to_pydatetime()
    if isinstance(v, int):
        return v
    # Excel 不接受控制字元（\x00–\x1f，除了 Tab / 換行），寫入前移除
    return _XL_ILLEGAL.sub("", v if isinstance(v, str) else str(v))


def _xl_put(ws, row: list) -> None:
    ws.append([_xl_value(v) for v in row])
    for cell in ws[ws.max_row]:
        # 以 = 開頭的文字（欄名、備註等）一律存成文字，不讓 Excel 當公式執行
        if isinstance(cell.value, str) and cell.value.startswith("="):
            cell.data_type = "s"


def _xl_write_df(ws, df: pd.DataFrame) -> None:
    """把整份資料寫進工作表：紫底金字表頭、凍結首列、依內容調欄寬、日期格式。"""
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    _xl_put(ws, [str(c) for c in df.columns])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFD400")
        cell.fill = PatternFill("solid", fgColor="4B0082")
    for row in df.itertuples(index=False, name=None):
        _xl_put(ws, list(row))
    ws.freeze_panes = "A2"
    for i, c in enumerate(df.columns, 1):
        sample = [str(c)] + [str(v) for v in df[c].head(200).tolist()]
        w = max(sum(2 if ord(ch) > 0x2E7F else 1 for ch in s) for s in sample)
        ws.column_dimensions[get_column_letter(i)].width = min(max(8, w + 2), 40)
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            for (cell,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                cell.number_format = "yyyy-mm-dd"


def clean_report_xlsx(ds: "Dataset", created: str) -> bytes:
    """清理報告 Excel：摘要、處理步驟、各欄位處理、警告、Clean Data 五張工作表。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    rep = ds.clean_report
    if ds.clean is None or rep is None:
        raise AnalysisError("尚未產生清理後資料，請先到第3部執行清理。")

    head_font = Font(bold=True, color="FFD400")
    head_fill = PatternFill("solid", fgColor="4B0082")
    thin = Side(style="thin", color="999999")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")
    fill_skip = PatternFill("solid", fgColor="FFF7C2")
    fill_drop = PatternFill("solid", fgColor="FFD9E6")

    put = _xl_put

    def table(ws, header: list, rows: list, widths: list[int] | None = None):
        put(ws, header)
        h = ws.max_row
        for cell in ws[h]:
            cell.font, cell.fill, cell.border = head_font, head_fill, box
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for r in rows:
            put(ws, r)
            for cell in ws[ws.max_row]:
                cell.border, cell.alignment = box, wrap
        for i, w in enumerate(widths or [], 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        return h

    wb = Workbook()
    # 1. 摘要
    ws = wb.active
    ws.title = "摘要"
    ws.append(["丁—丁 Dr. J 研究所 ─ 清理報告"])
    ws["A1"].font = Font(bold=True, size=14, color="4B0082")
    put(ws, ["資料檔", ds.name])
    put(ws, ["產生時間", created])
    put(ws, ["清理模式", "自動模式" if rep.get("mode") == "auto" else "自訂模式"])
    for r in range(2, 5):
        ws.cell(r, 1).font = Font(bold=True)
    b, a = rep["before"], rep["after"]
    ws.append([])
    table(ws, ["項目", "清理前", "清理後"], [
        ["列數", b["n_rows"], a["n_rows"]], ["欄數", b["n_cols"], a["n_cols"]],
        ["缺失格數", b["n_missing"], a["n_missing"]],
        ["完整率 (%)", b["completeness_pct"], a["completeness_pct"]],
    ], widths=[16, 40, 14])

    # 2. 處理步驟
    ws = wb.create_sheet("處理步驟")
    table(ws, ["#", "步驟", "說明", "數量"],
          [[i, s.get("action"), s.get("detail"), s.get("count")] for i, s in enumerate(rep.get("steps", []), 1)],
          widths=[5, 28, 80, 22])
    ws.freeze_panes = "A2"

    # 3. 各欄位處理
    ws = wb.create_sheet("各欄位處理")
    cols = rep.get("columns") or {"columns": ["欄位", "型態", "缺失數", "缺失率", "處理方式", "說明"], "rows": []}
    table(ws, cols["columns"], cols["rows"] or [["（沒有需要處理的欄位）"]], widths=[22, 12, 10, 10, 26, 70])
    ws.freeze_panes = "A2"
    for r in range(2, ws.max_row + 1):
        how = str(ws.cell(r, 5).value or "")
        fill = fill_skip if "跳過" in how else fill_drop if "刪除" in how else None
        if fill:
            for cell in ws[r]:
                cell.fill = fill

    # 4. 警告
    ws = wb.create_sheet("警告")
    warns = rep.get("warnings") or []
    table(ws, ["#", "內容"], [[i, w] for i, w in enumerate(warns, 1)] or [["", "無"]], widths=[5, 110])

    # 5. Clean Data
    _xl_write_df(wb.create_sheet("Clean Data"), ds.clean)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def rows_page(df: pd.DataFrame, offset: int, limit: int) -> dict:
    page = df.iloc[offset: offset + limit]
    return {"columns": [str(c) for c in df.columns],
            "rows": [[_cell(v) for v in r] for r in page.itertuples(index=False)],
            "total": int(len(df)), "offset": int(offset)}
