"""
专属AI伙伴 – 主入口
启动 FastAPI 服务，加载所有模块，注册路由和中间件。
"""
import os
import json
import asyncio
import logging
import uvicorn
from fastapi import FastAPI
from modules.api.routes import router, admin_router
from modules.api.middleware import TimedMiddleware, URLSpellCheckMiddleware
from modules.wecom.handler import router as wecom_router
from modules.config import config, PROJECT_ROOT
from modules.memory.store import (
    add_memory, get_memory_stats,
    apply_decay, clean_expired_recycle
)
from modules.memory.vector import sync_chroma

# 配置日志
log_enabled = config["service"].get("log_enabled", False)
log_level = logging.INFO if log_enabled else logging.WARNING
logging.basicConfig(
    level=log_level,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("main")

app = FastAPI(title="专属AI伙伴")

# 注册中间件（按添加顺序逆序执行）
app.add_middleware(TimedMiddleware)
app.add_middleware(URLSpellCheckMiddleware)

# 注册路由
app.include_router(router)
app.include_router(admin_router)
app.include_router(wecom_router)


# ========== 启动时初始化 ==========

def load_init_knowledge():
    """加载初始化知识（可选）"""
    init_path = os.path.join(PROJECT_ROOT, "init.json")
    if not os.path.exists(init_path):
        return
    with open(init_path, "r", encoding="utf-8") as f:
        knowledge = json.load(f)
    for key, value in knowledge.items():
        if isinstance(value, dict):
            for k, v in value.items():
                add_memory(f"初始化知识: {key}.{k}: {v}", m_type="preference", priority="high")
        else:
            add_memory(f"初始化知识: {key}: {value}", m_type="preference", priority="high")
    logger.info("已加载初始化知识")


@app.on_event("startup")
async def startup():
    """服务启动时执行初始化"""
    # 同步 ChromaDB
    sync_chroma()
    logger.info("ChromaDB 同步完成")

    # 加载初始化知识
    load_init_knowledge()

    # 启动时清理过期回收站
    days = config["service"]["recycle_bin_retention_days"]
    cleaned = clean_expired_recycle(retention_days=days)
    if cleaned > 0:
        logger.info(f"启动时清理了 {cleaned} 条过期回收站记忆")

    # 启动时执行记忆衰减
    strategy = config["memory"].get("decay_strategy", "lru")
    max_mem = config["memory"].get("decay_max_memories", 500)
    removed = apply_decay(max_memories=max_mem, decay_strategy=strategy)
    if removed > 0:
        logger.info(f"启动时衰减了 {removed} 条低频记忆")

    # 启动后台定时维护任务
    asyncio.create_task(periodic_maintenance())


async def periodic_maintenance():
    """后台定时维护任务：定期执行衰减和回收站清理"""
    interval = config["memory"].get("decay_check_interval", 3600)
    while True:
        await asyncio.sleep(interval)
        try:
            days = config["service"]["recycle_bin_retention_days"]
            cleaned = clean_expired_recycle(retention_days=days)
            if cleaned > 0:
                logger.info(f"定时清理了 {cleaned} 条过期回收站记忆")

            strategy = config["memory"].get("decay_strategy", "lru")
            max_mem = config["memory"].get("decay_max_memories", 500)
            removed = apply_decay(max_memories=max_mem, decay_strategy=strategy)
            if removed > 0:
                logger.info(f"定时衰减了 {removed} 条低频记忆")
        except Exception as e:
            logger.error(f"定时维护任务异常: {e}", exc_info=True)


# ========== 健康检查 ==========

@app.get("/health")
async def health():
    """服务健康检查"""
    stats = get_memory_stats()
    return {
        "status": "running",
        **stats,
        "decay_strategy": config["memory"].get("decay_strategy", "lru"),
        "recycle_retention_days": config["service"]["recycle_bin_retention_days"]
    }


if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=config["service"]["host"],
        port=config["service"]["port"],
        log_level="info"
    )
