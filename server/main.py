"""丁—丁 Dr. J 研究所 ─ 本機伺服器 (FastAPI)."""
from __future__ import annotations

import os
import traceback
import warnings

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import data as D
from .charts import CHARTS, MAX_DPI, MIME, public_charts, render, render_preview
from .cleaning import _stats, clean_dataset
from .core import AnalysisError, to_jsonable
from .derive import apply_rule
from .methods import METHODS, public_specs
from .quality import detect_sentinels, profile

warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "static")
SAMPLE = os.path.join(ROOT, "sample_data", "demo_clinical.csv")
MAX_UPLOAD = 200 * 1024 * 1024

app = FastAPI(title="丁—丁 BIOSTAT LAB")


@app.middleware("http")
async def no_cache(request: Request, call_next):
    resp = await call_next(request)
    if not request.url.path.startswith("/vendor/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.exception_handler(AnalysisError)
async def analysis_error(_: Request, exc: AnalysisError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def unexpected_error(_: Request, exc: Exception):
    traceback.print_exc()
    return JSONResponse(status_code=500, content={"detail": f"計算時發生錯誤：{type(exc).__name__}: {exc}"})


def ok(obj) -> JSONResponse:
    return JSONResponse(content=to_jsonable(obj))


@app.get("/api/methods")
def methods():
    return ok(public_specs())


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    content = await file.read()
    if len(content) > MAX_UPLOAD:
        raise AnalysisError("檔案超過 200 MB")
    ds = D.read_upload(file.filename or "data.csv", content)
    return ok(ds.info())


@app.post("/api/sample")
def sample():
    if not os.path.exists(SAMPLE):
        raise AnalysisError("找不到範例資料，請執行 python tools/make_sample.py")
    with open(SAMPLE, "rb") as f:
        ds = D.read_upload("demo_clinical.csv", f.read())
    return ok(ds.info())


@app.post("/api/open-tab")
def open_tab(request: Request):
    """用預設瀏覽器的一般分頁開啟本站（選檔視窗被自動化工具擋掉時用）。只開本站自己的網址。"""
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise AnalysisError("請從本站頁面操作")  # 其他網站無法跨站送出 JSON，避免被拿來亂開分頁
    import webbrowser
    webbrowser.open(f"http://127.0.0.1:{request.url.port or 8000}/#upload")
    return ok({"opened": True})


@app.get("/api/current")
def current():
    ds_id = D.CURRENT["id"]
    return ok({"dataset": D.STORE[ds_id].info() if ds_id in D.STORE else None})


@app.get("/api/datasets/{ds_id}")
def dataset_info(ds_id: str):
    return ok(D.get_ds(ds_id).info())


@app.get("/api/datasets/{ds_id}/profile")
def dataset_profile(ds_id: str, version: str = "raw"):
    ds = D.get_ds(ds_id)
    df = ds.frame(version)
    return ok(profile(df, ds.meta if version == "raw" else {}))


class CleanOptions(BaseModel):
    mode: str = "auto"          # auto：自動清理；custom：只刪除勾選欄位有缺失的列
    protected: list[str] = []   # 自動模式：缺失就刪除整列的欄位
    skip: list[str] = []        # 自動模式：缺失值不處理的欄位
    drop_na: list[str] = []     # 自訂模式：有缺失就刪除該列的欄位


@app.post("/api/datasets/{ds_id}/clean")
def dataset_clean(ds_id: str, opts: CleanOptions):
    ds = D.get_ds(ds_id)
    o = opts.model_dump()
    o["protected"] = [c for c in o.get("protected", []) if c not in ds.derived]
    o["skip"] = [c for c in o.get("skip", []) if c not in ds.derived]
    o["drop_na"] = [c for c in o.get("drop_na", []) if c not in ds.derived]
    # 衍生分組變數不參與清理（不插補）；清理後依「清理後的來源變數」重新切分，切點維持不變
    clean, report = clean_dataset(ds.raw.drop(columns=[c for c in ds.derived if c in ds.raw.columns]), ds.meta, o)
    kept = [n for n, r in ds.derived.items() if apply_rule(clean, n, r)]
    lost = [n for n in ds.derived if n not in kept]
    if ds.derived:
        report["steps"].append({"action": "重新產生衍生分組變數", "count": len(kept), "detail":
                                (f"{'、'.join(kept)} 依清理後的來源變數重新切分（切點不變，插補後的數值也會被分組）" if kept else "")
                                + (f"；{'、'.join(lost)} 的來源變數已在清理時刪除，清理後資料沒有這些變數" if lost else "")})
        report["after"] = _stats(clean)
    ds.clean = clean
    ds.clean_report = report
    return ok({"dataset": ds.info(), "report": report})


def add_derived(ds, rule: dict) -> tuple[str, list[str]]:
    """把切分規則套用到原始與清理後資料；名稱和原有欄位衝突時自動改名。"""
    notes = []
    name = rule["name"]
    taken = set(map(str, ds.raw.columns)) | (set(map(str, ds.clean.columns)) if ds.clean is not None else set())
    if name not in ds.derived and name in taken:
        base, i = name, 2
        while f"{base}_{i}" in taken:
            i += 1
        name = f"{base}_{i}"
        notes.append(f"「{base}」已是原有欄位名稱，新變數改名為「{name}」。")
    elif name in ds.derived:
        notes.append(f"已覆蓋先前建立的分組變數「{name}」。")
    rule = {**rule, "name": name}
    ds.derived[name] = rule
    apply_rule(ds.raw, name, rule)
    if ds.clean is not None and not apply_rule(ds.clean, name, rule):
        notes.append(f"清理後資料沒有來源變數「{rule['source']}」，因此只加到原始資料。")
    return name, notes


@app.delete("/api/datasets/{ds_id}/derived/{name}")
def delete_derived(ds_id: str, name: str):
    ds = D.get_ds(ds_id)
    if name not in ds.derived:
        raise AnalysisError(f"「{name}」不是本站建立的分組變數，無法刪除")
    ds.derived.pop(name)
    for df in (ds.raw, ds.clean):
        if df is not None and name in df.columns:
            df.drop(columns=[name], inplace=True)
    return ok({"dataset": ds.info()})


@app.get("/api/datasets/{ds_id}/rows")
def dataset_rows(ds_id: str, version: str = "raw", offset: int = 0, limit: int = 50):
    ds = D.get_ds(ds_id)
    df = ds.frame(version)
    return ok(D.rows_page(df, max(0, offset), max(1, min(limit, 500))))


@app.get("/api/datasets/{ds_id}/download")
def dataset_download(ds_id: str, version: str = "clean"):
    ds = D.get_ds(ds_id)
    df = ds.frame(version)
    base = os.path.splitext(ds.name)[0]
    fname = f"{base}_{'clean' if version == 'clean' else 'raw'}.csv"
    from urllib.parse import quote
    return Response(content=D.to_csv_bytes(df), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"})


@app.get("/api/datasets/{ds_id}/clean_report.xlsx")
def clean_report_download(ds_id: str):
    from datetime import datetime
    from urllib.parse import quote
    ds = D.get_ds(ds_id)
    content = D.clean_report_xlsx(ds, datetime.now().strftime("%Y-%m-%d %H:%M"))
    fname = f"{os.path.splitext(ds.name)[0]}_cleaning_report.xlsx"
    return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"})


class AnalyzeBody(BaseModel):
    method: str
    params: dict = {}
    version: str = "raw"
    dataset_id: str | None = None


@app.post("/api/analyze")
def analyze(body: AnalyzeBody):
    spec = METHODS.get(body.method)
    if not spec:
        raise AnalysisError(f"未知的分析方法：{body.method}")
    df = None
    if spec["needs_data"]:
        ds = D.get_ds(body.dataset_id)
        version = body.version if (body.version != "clean" or ds.clean is not None) else "raw"
        df = ds.frame(version)
    params = {}
    for prm in spec["params"]:
        v = body.params.get(prm["name"], prm.get("default"))
        if prm["type"] == "columns" and not isinstance(v, list):
            v = [] if v in (None, "") else [v]
        if prm.get("required") and prm["type"] in ("column", "columns") and not v:
            raise AnalysisError(f"請選擇：{prm['label']}")
        params[prm["name"]] = v
    res = spec["fn"](df, params)
    if df is not None and version == "raw":
        for w in sentinel_warnings(df, params):
            res.warn(w)
    if df is not None and body.method != "cutpoint":
        for c in used_columns(df, params):
            rule = ds.derived.get(c)
            if rule and rule.get("adj_note"):
                res.warn(f"「{c}」的切點是從這份資料挑出的最佳切點，本結果的 p 值與 HR 未校正、會偏樂觀。{rule['adj_note']}。"
                         "報告時請寫校正後 p，或在獨立資料驗證。")
                # KM 依這個變數分組時，圖上的 p 也標明未校正（圖常被直接拿去用）
                for fig in res.plots:
                    km = fig.get("km")
                    if km and km.get("p_text") and params.get("group") == c and "(unadjusted)" not in km["p_text"]:
                        old = km["p_text"]
                        km["p_text"] = old + " (unadjusted)"
                        for a in fig["layout"].get("annotations", []):
                            if a.get("text") == old:
                                a["text"] = km["p_text"]
    out = res.to_dict()
    rule = getattr(res, "derive", None)
    if rule and df is not None:
        name, notes = add_derived(ds, rule)
        out["derived"] = {"name": name, "labels": rule["labels"], "source": rule["source"], "method": rule.get("method_label")}
        out["warnings"] = notes + out["warnings"]
        out["summary"].append(f"✔ 已新增分組變數「{name}」（{' / '.join(rule['labels'])}）到資料集，"
                              "可直接在 KM、Cox、卡方、t 檢定、Table 1 選用，也能拿來畫圖。")
        out["dataset_info"] = ds.info()
    return ok(out)


def used_columns(df, params: dict) -> list[str]:
    used = []
    for v in params.values():
        for c in (v if isinstance(v, list) else [v]):
            if isinstance(c, str) and c in df.columns and c not in used:
                used.append(c)
    return used


def sentinel_warnings(df, params: dict) -> list[str]:
    used = used_columns(df, params)
    sent = detect_sentinels(df[used]) if used else {}
    return [f"原始資料「{c}」含疑似缺失代碼 {', '.join(codes)}，目前被當成真實數值，圖表 / 結果可能失真。建議先到第3部清理。"
            for c, codes in sent.items()]


# ---------------- seaborn 繪圖 ----------------
class ChartBody(BaseModel):
    chart: str
    params: dict = {}
    version: str = "raw"
    dataset_id: str | None = None
    format: str = "png"
    dpi: int = 300


def _chart_inputs(body: ChartBody):
    spec = CHARTS.get(body.chart)
    if not spec:
        raise AnalysisError(f"未知的圖形：{body.chart}")
    df, version = None, "raw"
    if spec["needs_data"]:
        ds = D.get_ds(body.dataset_id)
        version = body.version if (body.version != "clean" or ds.clean is not None) else "raw"
        df = ds.frame(version)
    params = {}
    for prm in spec["params"]:
        v = body.params.get(prm["name"], prm.get("default"))
        if prm["type"] == "columns" and not isinstance(v, list):
            v = [] if v in (None, "") else [v]
        if prm.get("required") and prm["type"] in ("column", "columns") and not v and not prm.get("show_if"):
            raise AnalysisError(f"請選擇：{prm['label']}")
        params[prm["name"]] = v
    return spec, df, version, params


@app.get("/api/charts")
def charts():
    return ok(public_charts())


@app.post("/api/chart")
def chart_preview(body: ChartBody):
    spec, df, version, params = _chart_inputs(body)
    out = render_preview(df, body.chart, params)
    if df is not None and version == "raw":
        out["warnings"] += sentinel_warnings(df, params)
    return ok(out)


@app.post("/api/chart/download")
def chart_download(body: ChartBody):
    from urllib.parse import quote
    spec, df, _, params = _chart_inputs(body)
    dpi = max(50, min(int(body.dpi or 300), MAX_DPI))
    img, _, _ = render(df, body.chart, params, body.format, dpi)
    fname = f"{body.chart}_{dpi}dpi.{body.format}"
    return Response(content=img, media_type=MIME[body.format],
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"})


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
