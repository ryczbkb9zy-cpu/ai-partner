"""
核心 API 路由：/v1/chat/completions（OpenAI 兼容）及完整管理路由。
使用 httpx 异步客户端避免阻塞事件循环。
"""
import time
import logging
import asyncio
import httpx
from fastapi import APIRouter, Request, HTTPException
from modules.config import config
from modules.persona.prompt import get_final_prompt
from modules.memory.store import (
    retrieve_memories, add_memory, update_memory, soft_delete_memory,
    restore_memory, get_all_memories, get_all_recycle,
    get_pending_memories, approve_pending_memory, reject_pending_memory,
    apply_decay, clean_expired_recycle, get_memory_stats
)
from modules.security.guard import rate_limit, filter_dangerous
from modules.memory.refiner import async_refine
from modules.memory.sessions import (
    get_current_session, save_turn, search_history,
    get_recent_context, compress_session
)
from modules.skills.refiner import async_refine_skill, get_skills_context

router = APIRouter()
admin_router = APIRouter(prefix="/admin")
logger = logging.getLogger("api.routes")

# 复用 httpx 异步客户端（连接池）
_http_client = None


def _get_client():
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(timeout=config["deepseek"]["timeout"])
    return _http_client


# ==================== 核心对话接口 ====================

@router.post("/v1/chat/completions")
async def chat_completions(request: Request):
    """OpenAI 兼容的对话补全接口"""
    # 安全：频率限制
    rate_limit(request, max_per_minute=config["deepseek"]["rate_limit"])

    # 解析请求体
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="请求格式错误，请提供合法的 JSON。")

    # 忽略未知参数
    allowed_keys = {"model", "messages", "temperature", "max_tokens", "stream"}
    unknown = [k for k in body if k not in allowed_keys]
    if unknown:
        logger.info(f"忽略未知参数: {unknown}")

    messages = body.get("messages", [])
    if not messages:
        raise HTTPException(status_code=400, detail="缺少 messages 字段。")

    # 提取用户最后一条消息
    last_msg = messages[-1]
    user_message = last_msg["content"] if last_msg.get("role") == "user" else ""

    # 安全：危险指令过滤
    filter_dangerous(user_message)

    # 处理 /compress 指令
    if user_message.strip().startswith("/compress"):
        session_id = get_current_session()
        recent = get_recent_context(session_id, limit=20)
        if not recent:
            return {
                "id": "compress",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": "compress",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "当前会话无可压缩内容。"}}]
            }
        # 用 Flash 模型快速摘要
        summary_prompt = f"请用一句话（不超过50字）概括以下对话要点：\n{recent}"
        try:
            client = _get_client()
            comp_resp = await client.post(
                f"{config['deepseek']['api_base']}/chat/completions",
                headers={"Authorization": f"Bearer {config['deepseek']['api_key']}", "Content-Type": "application/json"},
                json={
                    "model": "deepseek-v4-flash",
                    "messages": [{"role": "user", "content": summary_prompt}],
                    "temperature": 0.3, "max_tokens": 100
                }
            )
            comp_resp.raise_for_status()
            summary = comp_resp.json()["choices"][0]["message"]["content"]
        except Exception:
            summary = recent[:200]
        new_id = compress_session(session_id, summary)
        return {
            "id": "compress",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": "compress",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": f"✅ 已压缩。摘要：{summary}\n新会话 ID：{new_id}"}}]
        }

    # 会话历史：FTS5 搜索相关历史 + 最近上下文
    session_id = get_current_session()
    history_hits = search_history(user_message, limit=3)
    recent_ctx = get_recent_context(session_id, limit=6)
    history_context = ""
    if history_hits:
        history_context = "【相关历史对话】\n" + "\n".join([f"- {h[:200]}" for h in history_hits])
    if recent_ctx:
        if history_context:
            history_context += "\n\n"
        history_context += f"【最近对话】\n{recent_ctx}"

    # 记忆检索
    memory_context = await retrieve_memories(user_message)

    # 技能匹配
    skills_context = get_skills_context(user_message)

    # 构建 Prompt（人设 + 历史 + 技能 + 记忆）
    prompt = get_final_prompt(user_message, memory_context)
    if skills_context:
        prompt = prompt.replace("用户消息：", f"{skills_context}\n\n用户消息：")
    if history_context:
        prompt = prompt.replace("用户消息：", f"{history_context}\n\n用户消息：")

    # 模型选择：请求中指定 -> 配置默认值
    available_models = config["deepseek"].get("available_models", [])
    model = body.get("model", config["deepseek"]["main_model"])
    if available_models and model not in available_models:
        logger.warning(f"请求的模型 '{model}' 不在可用列表中，使用默认模型 {config['deepseek']['main_model']}")
        model = config["deepseek"]["main_model"]

    # 异步调用 DeepSeek V4 API（不阻塞事件循环）
    api_base = config["deepseek"].get("api_base", "https://api.deepseek.com/v1")
    try:
        client = _get_client()
        response = await client.post(
            f"{api_base}/chat/completions",
            headers={
                "Authorization": f"Bearer {config['deepseek']['api_key']}",
                "Content-Type": "application/json"
            },
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": user_message}
                ],
                "temperature": body.get("temperature", 0.7),
                "max_tokens": body.get("max_tokens", 2048)
            }
        )
        response.raise_for_status()
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="DeepSeek API 请求超时。")
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=502, detail=f"DeepSeek API 调用失败: HTTP {e.response.status_code}")
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"DeepSeek API 调用失败: {str(e)}")

    api_result = response.json()
    assistant_reply = api_result["choices"][0]["message"]["content"]

    # 保存对话到 Session（异步不阻塞）
    asyncio.create_task(_save_turn_async(session_id, user_message, assistant_reply))

    # 异步记忆提炼（不阻塞响应）
    # 从请求取当前消息 + 从 Session DB 取最近历史
    conv_parts = []
    for m in messages[-6:]:
        role = "用户" if m.get("role") == "user" else "AI"
        conv_parts.append(f"{role}: {m.get('content', '')}")
    conv_parts.append(f"AI: {assistant_reply}")
    # 补充 Session 历史（取最近 6 轮，避免消息太少）
    session_ctx = get_recent_context(session_id, limit=12)
    if session_ctx:
        conversation_text = f"【最近对话】\n{session_ctx}\n\n【本轮对话】\n" + "\n".join(conv_parts)
    else:
        conversation_text = "\n".join(conv_parts)
    asyncio.create_task(async_refine(conversation_text))
    asyncio.create_task(async_refine_skill(conversation_text))

    return {
        "id": api_result.get("id"),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": api_result.get("model"),
        "choices": api_result.get("choices", [])
    }


async def _save_turn_async(session_id: int, user_msg: str, ai_msg: str):
    """异步保存对话记录"""
    import asyncio as aio
    await aio.to_thread(save_turn, session_id, "user", user_msg)
    await aio.to_thread(save_turn, session_id, "assistant", ai_msg)


# ==================== 记忆管理接口 ====================

@admin_router.get("/memories")
async def list_memories():
    """获取所有活跃记忆"""
    return {"memories": get_all_memories()}


@admin_router.post("/memories")
async def create_memory(request: Request):
    """手动添加记忆（JSON body）"""
    body = await request.json()
    content = body.get("content", "")
    if not content:
        raise HTTPException(status_code=400, detail="缺少 content 字段")
    m_type = body.get("type", "other")
    priority = body.get("priority", "medium")
    tags = body.get("tags", [])
    mem = add_memory(content, m_type=m_type, priority=priority, tags=tags)
    return {"status": "success", "memory": mem}


@admin_router.put("/memories/{mem_id}")
async def edit_memory(mem_id: str, request: Request):
    """编辑记忆（自动冲突检测，JSON body）"""
    body = await request.json()
    content = body.get("content")
    priority = body.get("priority")
    tags = body.get("tags")
    result = update_memory(mem_id, content=content, priority=priority, tags=tags)
    if result is None:
        raise HTTPException(status_code=404, detail="记忆未找到")
    if isinstance(result, dict) and result.get("conflict"):
        raise HTTPException(status_code=409, detail=result["detail"])
    return {"status": "success", "memory": result}


@admin_router.delete("/memories/{mem_id}")
async def delete_memory(mem_id: str):
    """软删除记忆"""
    if soft_delete_memory(mem_id):
        return {"status": "success", "message": f"记忆 {mem_id} 已移入回收站"}
    raise HTTPException(status_code=404, detail="记忆未找到")


@admin_router.post("/memories/restore/{mem_id}")
async def restore_memory_from_recycle(mem_id: str):
    """从回收站恢复记忆（自动冲突检测）"""
    result = restore_memory(mem_id)
    if result is True:
        return {"status": "success", "message": f"记忆 {mem_id} 已恢复"}
    if result == "not_found":
        raise HTTPException(status_code=404, detail="记忆未在回收站中找到")
    if isinstance(result, dict) and result.get("conflict"):
        raise HTTPException(
            status_code=409,
            detail=f"记忆冲突：{result['detail']}，请手动处理后再恢复"
        )
    raise HTTPException(status_code=500, detail="恢复失败")


# ==================== 回收站管理 ====================

@admin_router.get("/recycle")
async def list_recycle():
    """查看回收站全部内容"""
    return {"recycle_bin": get_all_recycle()}


@admin_router.get("/recycle/pending")
async def list_pending():
    """查看所有 [待确认] 记忆"""
    return {"pending_memories": get_pending_memories()}


@admin_router.post("/recycle/pending/approve/{index}")
async def approve_pending(index: int):
    """审核通过一条 [待确认] 记忆"""
    result = approve_pending_memory(index)
    if result is True:
        return {"status": "success", "message": "待确认记忆已审核通过，移入主记忆库"}
    if result == "not_found":
        raise HTTPException(status_code=404, detail="未找到该待确认记忆")
    if isinstance(result, dict) and result.get("conflict"):
        raise HTTPException(status_code=409, detail=f"记忆冲突：{result['detail']}")
    raise HTTPException(status_code=500, detail="审核失败")


@admin_router.post("/recycle/pending/reject/{index}")
async def reject_pending(index: int):
    """拒绝一条 [待确认] 记忆（物理删除）"""
    if reject_pending_memory(index):
        return {"status": "success", "message": "待确认记忆已拒绝并删除"}
    raise HTTPException(status_code=404, detail="未找到该待确认记忆")


# ==================== 记忆维护 ====================

@admin_router.post("/memories/decay")
async def trigger_decay():
    """手动触发记忆衰减"""
    strategy = config["memory"].get("decay_strategy", "lru")
    max_mem = config["memory"].get("decay_max_memories", 500)
    count = apply_decay(max_memories=max_mem, decay_strategy=strategy)
    return {"status": "success", "removed_count": count, "strategy": strategy}


@admin_router.post("/recycle/clean")
async def trigger_clean():
    """手动触发回收站过期清理"""
    days = config["service"]["recycle_bin_retention_days"]
    count = clean_expired_recycle(retention_days=days)
    return {"status": "success", "cleaned_count": count}


# ==================== 服务状态 ====================

@admin_router.get("/status")
async def admin_status():
    """服务状态概览"""
    stats = get_memory_stats()
    return {
        "status": "running",
        **stats,
        "config": {
            "decay_strategy": config["memory"].get("decay_strategy", "lru"),
            "recycle_retention_days": config["service"]["recycle_bin_retention_days"],
            "rate_limit": config["deepseek"]["rate_limit"]
        }
    }
