"""
专属AI伙伴 - MCP 服务器
通过 MCP 协议将 AI 伙伴服务暴露给 CodeBuddy 调用。

提供以下工具：
1. chat - 对话（仅 deepseek-v4-pro / deepseek-v4-flash）
2. list_memories - 查看所有记忆
3. add_memory - 手动添加记忆
4. list_recycle - 查看回收站
5. list_pending - 查看待确认记忆
6. approve_pending - 审核通过待确认记忆
7. reject_pending - 拒绝待确认记忆
8. trigger_decay - 触发记忆衰减
9. trigger_clean - 清理回收站过期项
10. get_status - 服务状态
"""

import json
import sys
import httpx
from typing import Any

# ==================== 配置 ====================

AI_PARTNER_BASE = "http://127.0.0.1:8642"
ADMIN_BASE = f"{AI_PARTNER_BASE}/admin"

# ==================== MCP 协议实现 ====================


def send_response(response: dict):
    """通过 stdout 发送 JSON-RPC 响应"""
    print(json.dumps(response), flush=True)


def send_error(request_id: Any, code: int, message: str):
    send_response({
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message}
    })


def send_result(request_id: Any, result: Any):
    send_response({
        "jsonrpc": "2.0",
        "id": request_id,
        "result": result
    })


def send_log(message: str):
    """通过 stderr 发送日志（不影响 stdout 的 JSON-RPC 通信）"""
    print(f"[MCP Server] {message}", file=sys.stderr, flush=True)


# ==================== HTTP 调用封装 ====================


def http_get(path: str) -> dict:
    url = f"{ADMIN_BASE}{path}"
    resp = httpx.get(url, timeout=10)
    resp.raise_for_status()
    return resp.json()


def http_post(path: str, data: dict = None) -> dict:
    url = f"{ADMIN_BASE}{path}"
    resp = httpx.post(url, json=data or {}, timeout=10)
    resp.raise_for_status()
    return resp.json()


def http_post_raw(path: str, data: dict = None) -> dict:
    """直接调用 AI 伙伴的原始接口"""
    url = f"{AI_PARTNER_BASE}{path}"
    resp = httpx.post(url, json=data or {}, timeout=60)
    resp.raise_for_status()
    return resp.json()


# ==================== 工具实现 ====================


def tool_chat(params: dict) -> dict:
    """与 AI 伙伴对话"""
    message = params.get("message", "")
    model = params.get("model", "deepseek-v4-pro")
    if not message:
        return {"error": "缺少 message 参数"}

    # 尝试主模型（DeepSeek）
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": message}]
    }
    try:
        result = http_post_raw("/v1/chat/completions", payload)
        choices = result.get("choices", [])
        if choices:
            reply = choices[0]["message"]["content"]
            return {"reply": reply, "model": result.get("model")}
    except Exception as e:
        send_log(f"DeepSeek 调用失败: {e}")

    return {"error": "DeepSeek 调用失败，请检查 API Key 和服务状态"}


def tool_list_memories(params: dict) -> dict:
    """查看所有活跃记忆"""
    result = http_get("/memories")
    return result


def tool_add_memory(params: dict) -> dict:
    """手动添加记忆"""
    content = params.get("content", "")
    if not content:
        return {"error": "缺少 content 参数"}
    m_type = params.get("type", "other")
    priority = params.get("priority", "medium")
    tags = params.get("tags", [])
    result = http_post("/memories", {
        "content": content,
        "type": m_type,
        "priority": priority,
        "tags": tags
    })
    return result


def tool_list_recycle(params: dict) -> dict:
    """查看回收站"""
    result = http_get("/recycle")
    return result


def tool_list_pending(params: dict) -> dict:
    """查看待确认记忆"""
    result = http_get("/recycle/pending")
    return result


def tool_approve_pending(params: dict) -> dict:
    """审核通过一条待确认记忆"""
    index = params.get("index")
    if index is None:
        return {"error": "缺少 index 参数"}
    result = http_post(f"/recycle/pending/approve/{index}")
    return result


def tool_reject_pending(params: dict) -> dict:
    """拒绝一条待确认记忆"""
    index = params.get("index")
    if index is None:
        return {"error": "缺少 index 参数"}
    result = http_post(f"/recycle/pending/reject/{index}")
    return result


def tool_trigger_decay(params: dict) -> dict:
    """触发记忆衰减"""
    result = http_post("/memories/decay")
    return result


def tool_trigger_clean(params: dict) -> dict:
    """清理回收站过期项"""
    result = http_post("/recycle/clean")
    return result


def tool_get_status(params: dict) -> dict:
    """获取服务状态"""
    result = http_get("/status")
    return result


# ==================== 工具注册表 ====================

TOOLS = {
    "chat": {
        "fn": tool_chat,
        "description": "与专属AI伙伴对话。支持 message（对话内容）和 model（可选，deepseek-v4-pro、deepseek-v4-flash 或 qwen3.6-pro 应急）参数。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "发送给 AI 伙伴的消息"},
                "model": {"type": "string", "description": "模型名称：deepseek-v4-pro（默认）、deepseek-v4-flash 或 qwen3.6-pro（应急）"}
            },
            "required": ["message"]
        }
    },
    "list_memories": {
        "fn": tool_list_memories,
        "description": "查看 AI 伙伴记住的所有内容（活跃记忆列表）",
        "inputSchema": {"type": "object", "properties": {}}
    },
    "add_memory": {
        "fn": tool_add_memory,
        "description": "手动添加一条记忆，让 AI 伙伴记住特定信息。支持 content（记忆内容）、type（类型）、priority（优先级）、tags（标签）参数。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "记忆内容"},
                "type": {"type": "string", "description": "记忆类型：preference / fact / habit / other"},
                "priority": {"type": "string", "description": "优先级：high / medium / low"},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "标签列表"}
            },
            "required": ["content"]
        }
    },
    "list_recycle": {
        "fn": tool_list_recycle,
        "description": "查看回收站中的已删除记忆",
        "inputSchema": {"type": "object", "properties": {}}
    },
    "list_pending": {
        "fn": tool_list_pending,
        "description": "查看所有待确认的记忆（AI 自动提炼但尚未审核的）",
        "inputSchema": {"type": "object", "properties": {}}
    },
    "approve_pending": {
        "fn": tool_approve_pending,
        "description": "审核通过一条待确认记忆，将其移入主记忆库",
        "inputSchema": {
            "type": "object",
            "properties": {
                "index": {"type": "integer", "description": "待确认记忆的索引（从 list_pending 结果中获取）"}
            },
            "required": ["index"]
        }
    },
    "reject_pending": {
        "fn": tool_reject_pending,
        "description": "拒绝一条待确认记忆，将其物理删除",
        "inputSchema": {
            "type": "object",
            "properties": {
                "index": {"type": "integer", "description": "待确认记忆的索引"}
            },
            "required": ["index"]
        }
    },
    "trigger_decay": {
        "fn": tool_trigger_decay,
        "description": "手动触发记忆衰减，清理低频记忆",
        "inputSchema": {"type": "object", "properties": {}}
    },
    "trigger_clean": {
        "fn": tool_trigger_clean,
        "description": "手动清理回收站中过期的记忆",
        "inputSchema": {"type": "object", "properties": {}}
    },
    "get_status": {
        "fn": tool_get_status,
        "description": "获取 AI 伙伴服务的运行状态和统计信息",
        "inputSchema": {"type": "object", "properties": {}}
    }
}


# ==================== JSON-RPC 消息处理 ====================


def handle_message(msg: dict):
    """处理一条 JSON-RPC 消息"""
    msg_id = msg.get("id")
    method = msg.get("method", "")

    if method == "initialize":
        # MCP 初始化
        send_result(msg_id, {
            "protocolVersion": "2024-11-05",
            "capabilities": {
                "tools": {}
            },
            "serverInfo": {
                "name": "ai-partner-mcp",
                "version": "1.0.0"
            }
        })
        send_log("MCP 服务器初始化完成")

    elif method == "notifications/initialized":
        # 初始化通知，无需回复
        send_log("MCP 客户端已确认初始化")

    elif method == "tools/list":
        # 列出所有可用工具
        tool_list = [
            {
                "name": name,
                "description": info["description"],
                "inputSchema": info["inputSchema"]
            }
            for name, info in TOOLS.items()
        ]
        send_result(msg_id, {"tools": tool_list})
        send_log(f"已列出 {len(tool_list)} 个工具")

    elif method == "tools/call":
        # 调用工具
        tool_name = msg.get("params", {}).get("name", "")
        arguments = msg.get("params", {}).get("arguments", {})

        if tool_name not in TOOLS:
            send_error(msg_id, -32601, f"未知工具: {tool_name}")
            return

        try:
            send_log(f"调用工具: {tool_name}, 参数: {arguments}")
            result = TOOLS[tool_name]["fn"](arguments)
            send_result(msg_id, {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}]})
        except Exception as e:
            send_log(f"工具调用失败: {e}")
            send_error(msg_id, -32603, f"工具调用失败: {str(e)}")

    else:
        send_error(msg_id, -32601, f"未知方法: {method}")


# ==================== 主循环 ====================


def main():
    send_log("MCP 服务器启动，等待 CodeBuddy 连接...")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            handle_message(msg)
        except json.JSONDecodeError as e:
            send_log(f"JSON 解析错误: {e}")
            # 没有 msg_id，发送通知级别的错误
            print(json.dumps({
                "jsonrpc": "2.0",
                "error": {"code": -32700, "message": f"JSON 解析错误: {str(e)}"}
            }), flush=True)


if __name__ == "__main__":
    main()
