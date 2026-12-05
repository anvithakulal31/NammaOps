"""Vercel Serverless WSGI Entrypoint for NammaOps."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any
from urllib.parse import parse_qs, unquote, urlencode

from werkzeug.middleware.proxy_fix import ProxyFix

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import app as _flask_app  # noqa: E402


class _VercelPathRewriteMiddleware:
    """Restore original PATH_INFO when Vercel rewrites /(.*) -> /api/index?__vpath=/$1."""

    def __init__(self, wsgi_app: Any) -> None:
        self.wsgi_app = wsgi_app

    def __call__(self, environ: dict[str, Any], start_response: Any) -> Any:
        qs = environ.get("QUERY_STRING", "")
        if "__vpath=" in qs:
            params = parse_qs(qs, keep_blank_values=True)
            vpaths = params.pop("__vpath", [])
            if vpaths:
                raw = unquote(vpaths[0])
                if raw in ("/api/index", "/api/index.py", "api/index", "api/index.py", ""):
                    environ["PATH_INFO"] = "/"
                else:
                    environ["PATH_INFO"] = raw if raw.startswith("/") else f"/{raw}"
                environ["QUERY_STRING"] = urlencode(params, doseq=True)
        elif environ.get("PATH_INFO") in ("/api/index", "/api/index.py"):
            environ["PATH_INFO"] = "/"
        return self.wsgi_app(environ, start_response)


# Apply ProxyFix for HTTPS headers behind Vercel edge, wrapped by path restoration middleware
if not isinstance(_flask_app.wsgi_app, _VercelPathRewriteMiddleware):
    _flask_app.wsgi_app = _VercelPathRewriteMiddleware(
        ProxyFix(_flask_app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
    )

app = _flask_app
