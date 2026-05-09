"""
中间件：耗时记录、URL 拼写错误检测。
"""
import time
import logging
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi.responses import JSONResponse
from fastapi import Request

logger = logging.getLogger("middleware")


class TimedMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.time()
        response = await call_next(request)
        process_time = (time.time() - start) * 1000
        logger.info(f"{request.method} {request.url.path} 耗时: {process_time:.2f}ms")
        response.headers["X-Process-Time"] = f"{process_time:.2f}ms"
        return response


class URLSpellCheckMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # 放行根路径、/health、/v1、/admin、/wecom 以及 favicon
        allowed_prefixes = ["/v1", "/health", "/admin", "/wecom", "/favicon.ico"]
        if not any(request.url.path.startswith(p) for p in allowed_prefixes) and request.url.path != "/":
            return JSONResponse(
                status_code=404,
                content={"detail": "URL拼写可能存在错误，请检查"}
            )
        return await call_next(request)
