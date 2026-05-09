"""
冲突检测：简单关键词/语义冲突判断（可扩展调用 DeepSeek）
"""
def detect_conflict(new_content, existing_memories):
    """
    检测新内容是否与某条记忆冲突。
    返回 {"conflict": False} 或 {"conflict": True, "memory": 冲突的记忆对象}
    """
    new_lower = new_content.lower()
    for mem in existing_memories:
        mem_lower = mem["content"].lower()
        # 示例：同一主体但偏好相反
        if "缩进" in new_lower and "缩进" in mem_lower:
            if ("空格" in new_lower and "tab" in mem_lower) or ("tab" in new_lower and "空格" in mem_lower):
                return {"conflict": True, "memory": mem}
        # 可扩展更多规则
    return {"conflict": False}
