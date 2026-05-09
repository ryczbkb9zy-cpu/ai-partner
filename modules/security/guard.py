"""
安全模块：频率限制、指令过滤
"""
import time
from fastapi import HTTPException, Request

_request_log = {}


def rate_limit(request: Request, max_per_minute=5):
    """请求频率限制（进程内内存计数，重启后重置）"""
    ip = request.client.host
    now = time.time()
    if ip not in _request_log:
        _request_log[ip] = []
    _request_log[ip] = [t for t in _request_log[ip] if now - t < 60]
    if len(_request_log[ip]) >= max_per_minute:
        raise HTTPException(status_code=429, detail="请求频率过高，请稍后再试。")
    _request_log[ip].append(now)


def filter_dangerous(content):
    """危险指令过滤"""
    dangerous_patterns = ["rm -rf", "shutdown", "sudo", "chmod 777"]
    for pattern in dangerous_patterns:
        if pattern in content:
            raise HTTPException(status_code=403, detail=f"检测到危险指令（{pattern}），已被拦截。")
