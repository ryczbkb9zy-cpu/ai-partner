"""
共享配置模块：全局唯一加载 config.yaml，支持环境变量覆盖和 ${VAR} 解析。
"""
import os
import re
import yaml


def _get_project_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


PROJECT_ROOT = _get_project_root()
CONFIG_PATH = os.path.join(PROJECT_ROOT, "config.yaml")

with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    _raw_text = f.read()

# 解析 ${ENV_VAR} 占位符
def _resolve_env(match):
    key = match.group(1)
    return os.getenv(key, "")

_resolved = re.sub(r'\$\{(\w+)\}', _resolve_env, _raw_text)
_raw_config = yaml.safe_load(_resolved)


def get_config():
    config = _raw_config
    # 环境变量仍可覆盖（双重保险）
    env_key = os.getenv("DEEPSEEK_API_KEY")
    if env_key:
        config["deepseek"]["api_key"] = env_key
    return config


config = get_config()
