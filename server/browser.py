"""瀏覽器版入口：在 Pyodide（瀏覽器內的 Python）直接呼叫 main.py 的 API 函式，不需要伺服器。

main.py 用到的 fastapi / pydantic 在這裡以極小的替身取代（只登錄路由與預設值），
所以本機伺服器版與單一 index.html 版共用同一份分析程式。
"""
from __future__ import annotations

import inspect
import json
import re
import sys
import traceback
import types
from urllib.parse import parse_qsl, unquote, urlsplit

ROUTES: list[tuple[str, re.Pattern, object]] = []


class Response:
    def __init__(self, content=b"", status_code=200, media_type="application/octet-stream", headers=None):
        self.body, self.status_code, self.media_type, self.headers = content, status_code, media_type, headers or {}


class JSONResponse(Response):
    def __init__(self, content=None, status_code=200):
        super().__init__(json.dumps(content, ensure_ascii=False, allow_nan=False).encode("utf-8"), status_code, "application/json")


class FastAPI:
    def __init__(self, **_):
        pass

    def _route(self, verb, path):
        # {name} 可能含有 %2F 解碼後的斜線，因此先比對未解碼的路徑，再逐一解碼
        rx = re.compile("^" + re.sub(r"\\{(\w+)\\}", r"(?P<\1>[^/]+)", re.escape(path)) + "$")

        def deco(fn):
            ROUTES.append((verb, rx, fn))
            return fn
        return deco

    def get(self, path):
        return self._route("GET", path)

    def post(self, path):
        return self._route("POST", path)

    def delete(self, path):
        return self._route("DELETE", path)

    def middleware(self, *_):
        return lambda fn: fn

    exception_handler = middleware

    def mount(self, *_, **__):
        pass


class BaseModel:
    def __init__(self, **data):
        for cls in reversed(type(self).__mro__):
            for k in cls.__dict__.get("__annotations__", {}):
                if k in data:
                    setattr(self, k, data[k])
                elif hasattr(type(self), k):
                    v = getattr(type(self), k)
                    setattr(self, k, v.copy() if isinstance(v, (list, dict)) else v)
                else:
                    raise ValueError(f"缺少欄位：{k}")

    def model_dump(self):
        return dict(self.__dict__)


class UploadFile:
    def __init__(self, filename="", content=b""):
        self.filename, self._content = filename, content

    async def read(self):
        return self._content


def _install_stubs():
    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
    mod("fastapi", FastAPI=FastAPI, File=lambda *a, **k: None, Request=type("Request", (), {}), UploadFile=UploadFile)
    mod("fastapi.responses", JSONResponse=JSONResponse, Response=Response)
    mod("fastapi.staticfiles", StaticFiles=lambda **k: None)
    mod("pydantic", BaseModel=BaseModel)


_install_stubs()
from . import charts, main  # noqa: E402
from .core import AnalysisError  # noqa: E402


def _call(verb, url, body, filename, content):
    parts = urlsplit(url)
    for v, rx, fn in ROUTES:
        m = rx.match(parts.path) if v == verb else None
        if not m:
            continue
        given = {k: unquote(s) for k, s in m.groupdict().items()}
        given.update(parse_qsl(parts.query, keep_blank_values=True))
        kw = {}
        for name, prm in inspect.signature(fn, eval_str=True).parameters.items():
            t = prm.annotation
            if t is UploadFile:
                kw[name] = UploadFile(filename, content)
            elif inspect.isclass(t) and issubclass(t, BaseModel):
                kw[name] = t(**json.loads(body or "{}"))
            elif name in given:
                kw[name] = t(given[name]) if t in (int, float) else given[name]
        out = fn(**kw)
        if inspect.iscoroutine(out):   # 只有 upload 是 async，且內部不會真的等待
            try:
                out.send(None)
            except StopIteration as e:
                return e.value
            raise RuntimeError("async API 在瀏覽器版無法等待")
        return out
    return JSONResponse({"detail": f"找不到 API：{verb} {parts.path}"}, 404)


def dispatch(verb, url, body=None, filename="", content=b""):
    """回傳 (狀態碼, 類型, Content-Disposition, bytes)。"""
    try:
        r = _call(verb, url, body, filename, content)
    except AnalysisError as e:
        r = JSONResponse({"detail": str(e)}, 400)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        r = JSONResponse({"detail": f"計算時發生錯誤：{type(e).__name__}: {e}"}, 500)
    data = r.body if isinstance(r.body, bytes) else str(r.body).encode("utf-8")
    return r.status_code, r.media_type, r.headers.get("Content-Disposition", ""), data


def add_font(path: str, alias: str, bold: bool):
    """瀏覽器讀不到系統字型：把下載的開源字型登錄成對應的字型名稱，繪圖設定與產生的程式碼不必改。"""
    from matplotlib.font_manager import FontEntry, fontManager
    fontManager.ttflist.append(FontEntry(fname=path, name=alias, style="normal", variant="normal",
                                         weight=700 if bold else 400, stretch="normal", size="scalable"))
    cached = getattr(fontManager, "_findfont_cached", None)
    if hasattr(cached, "cache_clear"):
        cached.cache_clear()
    charts.INSTALLED_FONTS.add(alias)
