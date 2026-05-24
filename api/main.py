# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# This file is part of MediaCrawler project.
# Repository: https://github.com/NanmiCoder/MediaCrawler/blob/main/api/main.py
# GitHub: https://github.com/NanmiCoder
# Licensed under NON-COMMERCIAL LEARNING LICENSE 1.1
#
# 声明：本代码仅供学习和研究目的使用。使用者应遵守以下原则：
# 1. 不得用于任何商业用途。
# 2. 使用时应遵守目标平台的使用条款和robots.txt规则。
# 3. 不得进行大规模爬取或对平台造成运营干扰。
# 4. 应合理控制请求频率，避免给目标平台带来不必要的负担。
# 5. 不得用于任何非法或不当的用途。
#
# 详细许可条款请参阅项目根目录下的LICENSE文件。
# 使用本代码即表示您同意遵守上述原则和LICENSE中的所有条款。

"""
MediaCrawler WebUI API Server
Start command: uvicorn api.main:app --port 8080 --reload
Or: python -m api.main
"""
import asyncio
import os
import subprocess
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI

# Load .env from project root (use abspath so relative __file__ still works)
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(dotenv_path=os.path.join(_PROJECT_ROOT, ".env"), override=True)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from .routers import crawler_router, data_router, websocket_router, analyze_router

app = FastAPI(
    title="MediaCrawler WebUI API",
    description="API for controlling MediaCrawler from WebUI",
    version="1.0.0"
)

# Get webui static files directory
WEBUI_DIR = os.path.join(os.path.dirname(__file__), "webui")

# CORS configuration - allow frontend dev server access
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8080",
        "http://localhost:5173",  # Vite dev server
        "http://localhost:3000",  # Backup port
        "http://127.0.0.1:8080",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
app.include_router(crawler_router, prefix="/api")
app.include_router(data_router, prefix="/api")
app.include_router(websocket_router, prefix="/api")
app.include_router(analyze_router, prefix="/api")


_DASHBOARD_BTN = """
<script>
(function() {
  function injectBtn() {
    if (document.getElementById('_dash-fab')) return;
    var a = document.createElement('a');
    a.id = '_dash-fab';
    a.href = '/dashboard';
    a.textContent = '✦ Analysis Dashboard';
    a.style.cssText = [
      'position:fixed', 'bottom:28px', 'right:28px',
      'z-index:2147483647',
      'background:#ff2442', 'color:#fff',
      'border-radius:50px', 'padding:13px 22px',
      'font-size:14px', 'font-weight:700',
      'font-family:-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif',
      'text-decoration:none', 'cursor:pointer',
      'box-shadow:0 4px 18px rgba(255,36,66,.5)',
      'transition:transform .15s,box-shadow .15s',
      'display:inline-block'
    ].join(';');
    a.onmouseover = function() { this.style.transform = 'translateY(-2px)'; this.style.boxShadow = '0 8px 28px rgba(255,36,66,.6)'; };
    a.onmouseout  = function() { this.style.transform = ''; this.style.boxShadow = '0 4px 18px rgba(255,36,66,.5)'; };
    document.body.appendChild(a);
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', injectBtn);
  } else {
    injectBtn();
  }
  // Also try after React mounts (up to 3s)
  setTimeout(injectBtn, 500);
  setTimeout(injectBtn, 1500);
  setTimeout(injectBtn, 3000);
})();
</script>
"""


@app.get("/")
async def serve_frontend():
    """Serve original WebUI with an injected Analysis Dashboard button"""
    index_path = os.path.join(WEBUI_DIR, "index.html")
    if os.path.exists(index_path):
        with open(index_path, "r", encoding="utf-8") as f:
            html = f.read()
        html = html.replace("</body>", _DASHBOARD_BTN + "</body>")
        return HTMLResponse(content=html)
    return RedirectResponse(url="/dashboard")


@app.get("/dashboard")
async def serve_dashboard():
    """XHS crawler dashboard"""
    dashboard_path = os.path.join(os.path.dirname(__file__), "dashboard.html")
    return FileResponse(dashboard_path)


@app.get("/api/health")
async def health_check():
    return {"status": "ok"}


@app.get("/api/env/check")
async def check_environment():
    """Check if MediaCrawler environment is configured correctly"""
    import shutil
    import sys

    # Locate uv: check PATH first, then common Windows install locations
    uv_cmd = shutil.which("uv")
    if not uv_cmd:
        home = os.path.expanduser("~")
        candidates = [
            os.path.join(home, ".cargo", "bin", "uv.exe"),
            os.path.join(home, ".local", "bin", "uv.exe"),
            os.path.join(os.environ.get("APPDATA", ""), "uv", "bin", "uv.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "uv", "bin", "uv.exe"),
        ]
        for c in candidates:
            if os.path.isfile(c):
                uv_cmd = c
                break

    if not uv_cmd:
        return {
            "success": False,
            "message": "uv command not found",
            "error": "Please ensure uv is installed. Visit https://docs.astral.sh/uv/",
        }

    try:
        process = await asyncio.create_subprocess_exec(
            uv_cmd, "run", "main.py", "--help",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=os.path.dirname(os.path.dirname(__file__)),  # project root
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=30.0)

        if process.returncode == 0:
            return {
                "success": True,
                "message": "MediaCrawler environment configured correctly",
                "output": stdout.decode("utf-8", errors="ignore")[:500],
            }
        else:
            error_msg = stderr.decode("utf-8", errors="ignore") or stdout.decode("utf-8", errors="ignore")
            return {
                "success": False,
                "message": "Environment check failed",
                "error": error_msg[:500],
            }
    except asyncio.TimeoutError:
        return {
            "success": False,
            "message": "Environment check timeout",
            "error": "Command execution exceeded 30 seconds",
        }
    except Exception as e:
        return {
            "success": False,
            "message": "Environment check error",
            "error": str(e),
        }


@app.get("/api/config/platforms")
async def get_platforms():
    """Get list of supported platforms"""
    return {
        "platforms": [
            {"value": "xhs", "label": "Xiaohongshu", "icon": "book-open"},
            {"value": "dy", "label": "Douyin", "icon": "music"},
            {"value": "ks", "label": "Kuaishou", "icon": "video"},
            {"value": "bili", "label": "Bilibili", "icon": "tv"},
            {"value": "wb", "label": "Weibo", "icon": "message-circle"},
            {"value": "tieba", "label": "Baidu Tieba", "icon": "messages-square"},
            {"value": "zhihu", "label": "Zhihu", "icon": "help-circle"},
        ]
    }


@app.get("/api/config/options")
async def get_config_options():
    """Get all configuration options"""
    return {
        "login_types": [
            {"value": "qrcode", "label": "QR Code Login"},
            {"value": "cookie", "label": "Cookie Login"},
        ],
        "crawler_types": [
            {"value": "search", "label": "Search Mode"},
            {"value": "detail", "label": "Detail Mode"},
            {"value": "creator", "label": "Creator Mode"},
        ],
        "save_options": [
            {"value": "jsonl", "label": "JSONL File"},
            {"value": "json", "label": "JSON File"},
            {"value": "csv", "label": "CSV File"},
            {"value": "excel", "label": "Excel File"},
            {"value": "sqlite", "label": "SQLite Database"},
            {"value": "db", "label": "MySQL Database"},
            {"value": "mongodb", "label": "MongoDB Database"},
        ],
    }


# Mount static resources - must be placed after all routes
if os.path.exists(WEBUI_DIR):
    assets_dir = os.path.join(WEBUI_DIR, "assets")
    if os.path.exists(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
    # Mount logos directory
    logos_dir = os.path.join(WEBUI_DIR, "logos")
    if os.path.exists(logos_dir):
        app.mount("/logos", StaticFiles(directory=logos_dir), name="logos")
    # Mount other static files (e.g., vite.svg)
    app.mount("/static", StaticFiles(directory=WEBUI_DIR), name="webui-static")


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)
