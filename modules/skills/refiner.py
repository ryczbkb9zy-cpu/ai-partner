"""
Skill 提炼器：对话后自动提取可复用方法，生成结构化技能文档。
"""
import os
import asyncio
import json
import logging
import httpx
import re
from datetime import datetime
from modules.config import PROJECT_ROOT, config

logger = logging.getLogger("skills")
SKILLS_DIR = os.path.join(PROJECT_ROOT, "data", "skills")
SKILLS_INDEX = os.path.join(PROJECT_ROOT, "data", "skills_index.json")

SKILL_SYSTEM = """你是一个技能提炼助手。从对话中提取 AI 助手的可复用方法或解决方案。

判断标准（满足任一即值得创建 Skill）：
1. 解决了一个具体问题（修 bug、配置优化、代码重构）
2. 涉及多步骤的工作流（先查 → 再改 → 后验证）
3. 你可能再次遇到同类场景

输出格式（JSON）：
{"create": true/false, "title": "技能名", "trigger": "触发条件", "steps": ["步骤1", "步骤2"], "note": "注意事项"}

若无值得固化的方法，只输出 {"create": false}"""


def _load_index():
    if not os.path.exists(SKILLS_INDEX):
        return []
    with open(SKILLS_INDEX, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_index(data):
    with open(SKILLS_INDEX, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _save_skill_file(filename: str, content: str):
    path = os.path.join(SKILLS_DIR, filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def refine_skill_sync(conversation_text: str, existing_skills: list) -> dict:
    """调用 DeepSeek 提炼技能"""
    api_base = config["deepseek"].get("api_base", "https://api.deepseek.com/v1")
    existing_titles = [s["title"] for s in existing_skills[-5:]]
    try:
        client = httpx.Client(timeout=15)
        response = client.post(
            f"{api_base}/chat/completions",
            headers={
                "Authorization": f"Bearer {config['deepseek']['api_key']}",
                "Content-Type": "application/json"
            },
            json={
                "model": config["deepseek"]["model"],
                "messages": [
                    {"role": "system", "content": SKILL_SYSTEM},
                    {"role": "user", "content": f"已有技能：{json.dumps(existing_titles, ensure_ascii=False)}\n\n对话内容：\n{conversation_text}"}
                ],
                "temperature": 0.2,
                "max_tokens": 400,
                "response_format": {"type": "json_object"}
            }
        )
        response.raise_for_status()
        result = response.json()["choices"][0]["message"]["content"]
        return json.loads(result)
    except Exception as e:
        logger.error(f"技能提炼失败: {e}")
        return {"create": False}


def process_skill_refinement(conversation_text: str):
    """处理技能提炼结果"""
    logger.warning(f"[技能提炼] 启动，文本长度: {len(conversation_text)}")
    existing = _load_index()
    raw = refine_skill_sync(conversation_text, existing)

    if not raw.get("create"):
        return

    title = raw.get("title", "untitled").strip()
    trigger = raw.get("trigger", "").strip()
    steps = raw.get("steps", [])
    note = raw.get("note", "")

    if not title or not steps:
        return

    # 去重
    if title in [s["title"] for s in existing]:
        logger.warning(f"[技能去重] 跳过已有技能: {title}")
        return

    # 生成文件名
    safe_name = re.sub(r'[^\w\-]', '_', title)[:40]
    filename = f"{datetime.now().strftime('%Y%m%d')}_{safe_name}.md"

    # 生成 Markdown 内容
    md_content = f"""# 🛠️ {title}

**创建时间**: {datetime.now().strftime('%Y-%m-%d %H:%M')}

## 触发条件
{trigger}

## 执行步骤
{chr(10).join(f'{i+1}. {s}' for i, s in enumerate(steps))}

## 注意事项
{note or '无'}

---
*自动生成于 AI 伙伴技能提炼器*
"""
    _save_skill_file(filename, md_content)

    # 更新索引
    existing.append({
        "title": title,
        "trigger": trigger,
        "filename": filename,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    _save_index(existing)
    logger.warning(f"[技能入库] {title} → {filename}")


async def async_refine_skill(conversation_text: str):
    """异步执行技能提炼"""
    await asyncio.to_thread(process_skill_refinement, conversation_text)


def search_skills(query: str, limit: int = 3) -> list:
    """关键词搜索匹配的技能（简单匹配）"""
    skills = _load_index()
    if not skills:
        return []
    query_lower = query.lower()
    scored = []
    for s in skills:
        score = 0
        if query_lower in s["title"].lower():
            score += 10
        if query_lower in s["trigger"].lower():
            score += 5
        if score > 0:
            scored.append((score, s))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [s for _, s in scored[:limit]]


def get_skills_context(query: str) -> str:
    """获取匹配的技能上下文（注入 prompt）"""
    matched = search_skills(query)
    if not matched:
        return ""
    lines = ["\n【可用技能（自动匹配）】"]
    for s in matched:
        try:
            path = os.path.join(SKILLS_DIR, s["filename"])
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read()[:400]
                lines.append(f"\n### {s['title']}\n{content}")
        except Exception:
            pass
    return "\n".join(lines)
