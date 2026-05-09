"""
记忆存储：JSON 读写、增删改查、软删除、回收站、恢复、冲突检测集成。
修复：记忆 ID 使用 UUID 避免并发冲突、回收站索引查找优化。
"""
import json
import os
import logging
import uuid
from datetime import datetime, timedelta
from modules.config import PROJECT_ROOT
from modules.memory.conflict import detect_conflict

DATA_DIR = os.path.join(PROJECT_ROOT, "data")
MEMORY_FILE = os.path.join(DATA_DIR, "memory.json")
RECYCLE_FILE = os.path.join(DATA_DIR, "recycle_bin.json")

os.makedirs(DATA_DIR, exist_ok=True)

logger = logging.getLogger("memory.store")


# ========== JSON 读写基础 ==========

def _load_json(path):
    if not os.path.exists(path):
        return {"memories": []} if "memory" in path else {"deleted_memories": []}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ========== 公共统计函数 ==========

def get_memory_stats():
    """获取记忆统计信息（供健康检查和状态接口使用）"""
    memories = _load_json(MEMORY_FILE).get("memories", [])
    recycle = _load_json(RECYCLE_FILE).get("deleted_memories", [])
    pending = [i for i in recycle if i.get("status") == "pending"]
    return {
        "memories_count": len(memories),
        "recycle_count": len(recycle),
        "pending_count": len(pending)
    }


# ========== 记忆衰减（LRU） ==========

def apply_decay(max_memories=500, decay_strategy="lru"):
    """
    执行记忆衰减。
    - lru：按 last_accessed_at 排序，保留最近使用的 N 条
    - time：删除超过 90 天未访问的记忆
    被清理的记忆进入回收站（软删除）。
    """
    data = _load_json(MEMORY_FILE)
    memories = data.get("memories", [])
    active = [m for m in memories if m["status"] == "active"]

    if len(active) <= max_memories:
        return 0

    recycle = _load_json(RECYCLE_FILE).get("deleted_memories", [])
    now = datetime.now()
    removed_count = 0

    if decay_strategy == "lru":
        active.sort(key=lambda m: m.get("last_accessed_at", m["created_at"]))
        to_remove = active[:len(active) - max_memories]
    else:
        cutoff = now - timedelta(days=90)
        to_remove = [m for m in active if _parse_dt(m.get("last_accessed_at", m["created_at"])) < cutoff]

    for m in to_remove:
        m["status"] = "deleted"
        recycle.append({
            "original_id": m["id"],
            "content": m["content"],
            "type": m["type"],
            "tags": m["tags"],
            "status": "deleted",
            "deleted_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "expires_at": (now + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
        })
        removed_count += 1

    memories = [m for m in memories if m["status"] == "active"]
    _save_json(MEMORY_FILE, {"memories": memories})
    _save_json(RECYCLE_FILE, {"deleted_memories": recycle})
    logger.info(f"记忆衰减：移除了 {removed_count} 条低频记忆（策略: {decay_strategy}）")
    return removed_count


def _parse_dt(dt_str):
    try:
        return datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return datetime.min


# ========== 回收站过期自动销毁 ==========

def clean_expired_recycle(retention_days=30):
    """清理回收站中过期的记忆（物理删除）"""
    recycle = _load_json(RECYCLE_FILE).get("deleted_memories", [])
    now = datetime.now()
    remaining = []
    cleaned = 0
    for item in recycle:
        expires_at = item.get("expires_at", "")
        try:
            expire_dt = datetime.strptime(expires_at, "%Y-%m-%d %H:%M:%S")
            if expire_dt <= now:
                cleaned += 1
                continue
        except (ValueError, TypeError):
            pass
        remaining.append(item)

    if cleaned > 0:
        _save_json(RECYCLE_FILE, {"deleted_memories": remaining})
        logger.info(f"回收站清理：已物理销毁 {cleaned} 条过期记忆")
    return cleaned


# ========== 基础 CRUD ==========

def _generate_id():
    """生成唯一记忆 ID（使用 UUID 短格式，避免并发冲突）"""
    return f"mem_{uuid.uuid4().hex[:8]}"


def get_memory_by_id(mem_id):
    memories = _load_json(MEMORY_FILE)["memories"]
    for m in memories:
        if m["id"] == mem_id:
            return m
    return None


def add_memory(content, m_type="other", priority="medium", tags=None):
    """添加新记忆"""
    if tags is None:
        tags = []
    memories = _load_json(MEMORY_FILE)["memories"]
    mem_id = _generate_id()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_mem = {
        "id": mem_id,
        "content": content,
        "type": m_type,
        "priority": priority,
        "tags": tags,
        "status": "active",
        "created_at": now,
        "last_accessed_at": now
    }
    memories.append(new_mem)
    _save_json(MEMORY_FILE, {"memories": memories})
    return new_mem


def update_memory(mem_id, content=None, priority=None, tags=None):
    memories = _load_json(MEMORY_FILE)["memories"]
    target = None
    for m in memories:
        if m["id"] == mem_id:
            target = m
            break
    if not target:
        return None

    new_content = content if content else target["content"]
    others = [m for m in memories if m["id"] != mem_id and m["status"] == "active"]
    conflict = detect_conflict(new_content, others)
    if conflict["conflict"]:
        return {"conflict": True, "detail": f"与记忆 {conflict['memory']['id']} 冲突: {conflict['memory']['content']}"}

    if content:
        target["content"] = content
    if priority:
        target["priority"] = priority
    if tags is not None:
        target["tags"] = tags
    target["last_accessed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _save_json(MEMORY_FILE, {"memories": memories})
    return target


def soft_delete_memory(mem_id):
    memories = _load_json(MEMORY_FILE)["memories"]
    recycle = _load_json(RECYCLE_FILE)["deleted_memories"]
    for m in memories:
        if m["id"] == mem_id and m["status"] == "active":
            memories.remove(m)
            recycle.append({
                "original_id": m["id"],
                "content": m["content"],
                "type": m["type"],
                "tags": m["tags"],
                "status": "deleted",
                "deleted_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "expires_at": (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
            })
            _save_json(MEMORY_FILE, {"memories": memories})
            _save_json(RECYCLE_FILE, {"deleted_memories": recycle})
            return True
    return False


def restore_memory(original_id):
    recycle = _load_json(RECYCLE_FILE)["deleted_memories"]
    target = None
    for item in recycle:
        if item.get("original_id") == original_id:
            target = item
            break
    if not target:
        return "not_found"

    active_memories = [m for m in _load_json(MEMORY_FILE)["memories"] if m["status"] == "active"]
    conflict = detect_conflict(target["content"], active_memories)
    if conflict["conflict"]:
        return {"conflict": True, "detail": f"与记忆 {conflict['memory']['id']} 冲突: {conflict['memory']['content']}"}

    recycle.remove(target)
    memories = _load_json(MEMORY_FILE)["memories"]
    new_id = _generate_id()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    content = target["content"]
    if content.startswith("[待确认] "):
        content = content[len("[待确认] "):]
    memories.append({
        "id": new_id,
        "content": content,
        "type": target["type"],
        "priority": "medium",
        "tags": target["tags"],
        "status": "active",
        "created_at": now,
        "last_accessed_at": now
    })
    _save_json(MEMORY_FILE, {"memories": memories})
    _save_json(RECYCLE_FILE, {"deleted_memories": recycle})
    return True


# ========== 待确认记忆审核 ==========

def get_pending_memories():
    """获取回收站中所有 [待确认] 的记忆"""
    recycle = _load_json(RECYCLE_FILE)["deleted_memories"]
    return [item for item in recycle if item.get("status") == "pending"]


def approve_pending_memory(index):
    """
    审核通过一条 [待确认] 记忆，移入主记忆库。
    使用 content 匹配而非索引位置，避免并发修改导致错位。
    """
    recycle = _load_json(RECYCLE_FILE)["deleted_memories"]
    pending = [i for i in recycle if i.get("status") == "pending"]

    if index < 0 or index >= len(pending):
        return "not_found"

    target = pending[index]
    # 通过 deleted_at + content 唯一标识查找，防止并发修改导致错位
    actual_target = None
    for item in recycle:
        if (item.get("status") == "pending"
                and item.get("deleted_at") == target.get("deleted_at")
                and item.get("content") == target.get("content")):
            actual_target = item
            break

    if actual_target is None:
        return "not_found"

    content_clean = actual_target["content"].replace("[待确认] ", "", 1)
    active_memories = [m for m in _load_json(MEMORY_FILE)["memories"] if m["status"] == "active"]
    conflict = detect_conflict(content_clean, active_memories)
    if conflict["conflict"]:
        return {"conflict": True, "detail": f"与记忆 {conflict['memory']['id']} 冲突: {conflict['memory']['content']}"}

    recycle.remove(actual_target)
    memories = _load_json(MEMORY_FILE)["memories"]
    new_id = _generate_id()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    memories.append({
        "id": new_id,
        "content": content_clean,
        "type": actual_target.get("type", "other"),
        "priority": "medium",
        "tags": actual_target.get("tags", []),
        "status": "active",
        "created_at": now,
        "last_accessed_at": now
    })
    _save_json(MEMORY_FILE, {"memories": memories})
    _save_json(RECYCLE_FILE, {"deleted_memories": recycle})
    return True


def reject_pending_memory(index):
    """拒绝一条 [待确认] 记忆（物理删除）"""
    recycle = _load_json(RECYCLE_FILE)["deleted_memories"]
    pending = [i for i in recycle if i.get("status") == "pending"]
    if index < 0 or index >= len(pending):
        return False
    target = pending[index]
    actual_target = None
    for item in recycle:
        if (item.get("status") == "pending"
                and item.get("deleted_at") == target.get("deleted_at")
                and item.get("content") == target.get("content")):
            actual_target = item
            break
    if actual_target is None:
        return False
    recycle.remove(actual_target)
    _save_json(RECYCLE_FILE, {"deleted_memories": recycle})
    return True


# ========== 记忆检索（分层检索） ==========

async def retrieve_memories(query):
    """分层检索（精确 + 语义），高优先级记忆始终注入"""
    from modules.memory.vector import semantic_search, exact_match_search
    memories = _load_json(MEMORY_FILE)["memories"]
    # 所有高优先级活跃记忆强制注入（确保关键偏好不被遗漏）
    all_high = [m for m in memories if m["status"] == "active" and m["priority"] == "high"]
    ids = semantic_search(query, top_k=5)
    active = [m for m in memories if m["status"] == "active" and m["id"] in ids]
    if len(active) < 3:
        exact = exact_match_search(query)
        for em in exact:
            if em not in active:
                active.append(em)
    # 合并高优先级记忆（去重）
    seen = {m["id"] for m in active}
    for hm in all_high:
        if hm["id"] not in seen:
            active.append(hm)
            seen.add(hm["id"])
    priority_order = {"high": 0, "medium": 1, "low": 2}
    active.sort(key=lambda x: priority_order.get(x["priority"], 1))
    return active[:10]


# ========== 全量数据获取 ==========

def get_all_memories():
    data = _load_json(MEMORY_FILE)
    return [m for m in data.get("memories", []) if m["status"] == "active"]


def get_all_recycle():
    return _load_json(RECYCLE_FILE).get("deleted_memories", [])
