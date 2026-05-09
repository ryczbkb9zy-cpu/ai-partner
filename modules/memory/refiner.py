"""
后台异步记忆提炼器
使用共享配置模块，避免重复加载 config.yaml。
"""
import asyncio
import logging
import httpx
import json
from datetime import datetime, timedelta
from modules.config import config
from modules.memory.store import _load_json, _save_json, RECYCLE_FILE, add_memory, MEMORY_FILE

logger = logging.getLogger("refiner")
DEBUG = config["memory"].get("refiner_debug", False)

# 复用 httpx 客户端
_refiner_client = None


def _get_client():
    global _refiner_client
    if _refiner_client is None:
        _refiner_client = httpx.Client(timeout=15)
    return _refiner_client


REFINER_SYSTEM = """你是一个知识提炼助手。从对话中提取用户的新偏好、习惯、项目信息或重要事实。

要求：
1. 只提取**之前未知**的新信息，已知信息不要重复
2. 每行一条，格式：类型|内容。类型必须是以下之一：
   - fact（客观事实，如姓名、地点、项目名）
   - preference（用户偏好，如喜欢的工具、习惯）
   - project（项目信息，如项目路径、技术栈）
   - other（其他值得记住的信息）
3. 简洁精准，每条不超过50字
4. 严格去重：和「已有记忆」语义相同的信息不要输出
5. 对话中的闲聊、问候、简单确认不要提取
6. 无新信息时只回复「无」"""


def refine_memory_sync(conversation_text, existing_memories):
    """调用 DeepSeek 提炼新记忆（同步，在 to_thread 中运行）"""
    api_base = config["deepseek"].get("api_base", "https://api.deepseek.com/v1")
    # 只取最近 10 条已有记忆的摘要，防止 prompt 过长
    recent_memories = [m["content"] for m in existing_memories[-10:]]
    try:
        client = _get_client()
        response = client.post(
            f"{api_base}/chat/completions",
            headers={
                "Authorization": f"Bearer {config['deepseek']['api_key']}",
                "Content-Type": "application/json"
            },
            json={
                "model": config["deepseek"]["model"],
                "messages": [
                    {"role": "system", "content": REFINER_SYSTEM},
                    {"role": "user", "content": f"已有记忆：{json.dumps(recent_memories, ensure_ascii=False)}\n\n对话内容：\n{conversation_text}"}
                ],
                "temperature": 0.2,
                "max_tokens": 500
            }
        )
        response.raise_for_status()
        result = response.json()["choices"][0]["message"]["content"]
        if DEBUG:
            logger.info(f"[提炼器输出]\n{result}")
        return result
    except Exception as e:
        logger.error(f"提炼失败: {e}")
        return ""


def process_refinement(conversation_text):
    """处理提炼结果，智能分类 + 语义去重"""
    logger.warning(f"[提炼启动] 文本长度: {len(conversation_text)}")
    existing = _load_json(MEMORY_FILE)["memories"]
    raw = refine_memory_sync(conversation_text, existing)
    logger.warning(f"[提炼输出] raw={repr(raw[:100]) if raw else 'EMPTY'}")
    if not raw or raw.strip() == "无":
        return

    lines = [line.strip() for line in raw.split("\n") if line.strip()]
    logger.warning(f"[提炼解析] {len(lines)} 行: {lines}")
    added = 0
    for line in lines:
        # 解析类型和内容
        if "|" in line:
            parts = line.split("|", 1)
            m_type = parts[0].strip()
            content = parts[1].strip()
        else:
            m_type = "other"
            content = line.strip()

        # 合法类型校验
        if m_type not in ("fact", "preference", "project", "other"):
            m_type = "other"

        # 精确去重
        if content in {m["content"].strip() for m in existing}:
            continue

        # 语义去重：用 ChromaDB 查相似记忆
        if _is_similar_to_existing(content):
            logger.warning(f"[语义去重] 跳过: {content[:60]}")
            continue

        # 自动标签
        auto_tags = _extract_tags(content, m_type)
        logger.warning(f"[自动学习] 入库: [{m_type}] {content[:60]}")

        add_memory(content, m_type=m_type, priority="high", tags=auto_tags)
        added += 1
        # 同步更新 existing 列表防止本轮重复
        existing.append({"content": content, "status": "active"})

    if added > 0:
        logger.info(f"[自动学习] 已提取 {added} 条新记忆")
    elif not DEBUG:
        pass  # 无新增是正常的


def _is_similar_to_existing(content: str) -> bool:
    """用 ChromaDB 语义搜索 + 距离阈值检查是否已有高度相似记忆"""
    try:
        from modules.memory.vector import collection
        results = collection.query(query_texts=[content], n_results=3, include=["distances"])
        if not results["ids"] or not results["ids"][0]:
            return False
        # 距离 < 0.3 视为高度相似（cosine 距离，越小越相似）
        distances = results.get("distances", [[1.0]])[0]
        return any(d < 0.3 for d in distances)
    except Exception:
        return False


def _extract_tags(content: str, m_type: str) -> list:
    """从内容中自动提取标签"""
    tags = []
    keywords = {
        "项目": "project", "开发": "project", "平台": "project",
        "AI": "ai", "DeepSeek": "deepseek", "Kimi": "kimi",
        "CodeBuddy": "codebuddy", "IDE": "ide", "Vue": "vue",
        "FastAPI": "fastapi", "Python": "python",
        "编辑": "editor", "缩进": "coding",
        "名字": "identity", "称呼": "identity", "叫": "identity",
        "纪实": "纪实AI工坊", "女娲": "private-nuwa",
    }
    for kw, tag in keywords.items():
        if kw.lower() in content.lower():
            tags.append(tag)
    return list(set(tags))[:5]  # 最多 5 个标签


async def async_refine(conversation_summary):
    """异步执行记忆提炼（不阻塞主线程）"""
    await asyncio.to_thread(process_refinement, conversation_summary)
