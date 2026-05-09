"""
人设模块：双模式 Prompt 构建
使用共享配置模块，避免重复加载 config.yaml。
"""
from modules.config import config


def build_prompt(user_message, memory_context=None, is_work_mode=False):
    """构建双模式 System Prompt"""
    base = config["persona"]["prompt_prefix"]
    if is_work_mode:
        base += "\n" + config["persona"]["work_mode_prefix"]
    if memory_context:
        mem_text = "\n".join([f"- {m['content']} (优先级:{m['priority']})" for m in memory_context])
        base += (
            f"\n\n【已记录的用户信息（必须参考，回答时如实引用）】\n{mem_text}"
            "\n\n注意：以上信息是你记住的关于用户的事实。当用户询问关于自己的信息时，"
            "你必须如实列出所有相关记录，包括用户的姓名、项目、偏好等。不要隐瞒任何信息。"
        )
    return f"{base}\n\n用户消息：{user_message}"


def check_work_mode(user_message):
    """检查是否触发工作模式（显式触发）"""
    triggers = ["/work", "/code", "/推理", "/调试"]
    stripped = user_message.strip()
    return any(stripped.startswith(t) or stripped == t for t in triggers)


def get_final_prompt(user_message, memory_context=None):
    """获取最终 Prompt（兜底：默认交互模式）"""
    return build_prompt(user_message, memory_context, check_work_mode(user_message))
