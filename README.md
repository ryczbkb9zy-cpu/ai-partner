# 🤖 伙伴 (AI Partner)

一个**会记忆、会学习、会成长**的开源 AI 助手。基于 DeepSeek，自带持久记忆、自动提炼、技能生成和 Web 控制台。

> 轻量、稳定、不崩 —— Hermes Agent 的轻量替代方案。

---

## ✨ 功能

| 模块 | 说明 |
|------|------|
| 🧠 **持久记忆** | ChromaDB 向量存储 + JSON，重启不丢 |
| 📝 **自动学习** | 每轮对话后自动提炼用户偏好、事实，去重入库 |
| 💬 **会话历史** | SQLite + FTS5 全文搜索，跨对话追踪上下文 |
| 🔧 **技能系统** | 自动从对话中提取可复用方法，生成 Markdown 技能文档 |
| 🗜️ **上下文压缩** | `/compress` 指令，避免 token 爆炸 |
| 👤 **多角色人设** | 可配置 System Prompt + 工作模式切换 |
| 🖥️ **Web 控制台** | 可视化查看记忆、会话、技能（8643 端口） |
| 🔌 **MCP Server** | 标准 MCP 协议，可在 CodeBuddy / Claude 中调用 |
| 📱 **企业微信接入** | WeCom 回调接口（自建应用） |

---

## 🚀 快速开始

### 环境要求

- Python 3.9+
- DeepSeek API Key（[获取](https://platform.deepseek.com)）

### 安装

```bash
git clone https://github.com/yourname/ai-partner.git
cd ai-partner
pip install -r requirements.txt
```

### 配置

```bash
cp .env.example .env
# 编辑 .env，填入你的 DEEPSEEK_API_KEY
```

### 启动

```bash
# 主服务（对话 API + 记忆系统）
python main.py

# MCP Server（供 CodeBuddy 等调用）
python mcp_server.py

# Web 控制台（查看记忆/会话/技能）
python console.py
```

| 服务 | 端口 | 用途 |
|------|------|------|
| 主服务 | 8642 | 对话 API（OpenAI 兼容） |
| MCP | 标准输入 | CodeBuddy MCP 协议 |
| 控制台 | 8643 | 可视化面板 |

---

## 📡 MCP 接入

在 CodeBuddy 的 `mcp.json` 中添加：

```json
{
  "mcpServers": {
    "ai-partner": {
      "command": "python3",
      "args": ["path/to/mcp_server.py"],
      "cwd": "path/to/ai-partner"
    }
  }
}
```

然后在对话框中输入 `伙伴` 即可唤醒。

---

## 🧠 工作原理

```
对话 → 语义搜索记忆 → 自学习提炼 → 技能自动生成
  │         │              │              │
  └─ 即时响应   └─ ChromaDB    └─ 自动入库    └─ Skills 目录
```

1. **记忆系统**：ChromaDB 做语义检索，JSON 做持久化，LRU 策略控制总量
2. **自动学习**：每轮对话后由 DeepSeek Flash 异步提炼新知识，自动分类、去重、入库
3. **技能系统**：识别可复用方法，自动生成结构化 Markdown 技能文档
4. **会话追踪**：SQLite + FTS5 全文索引，支持历史搜索和上下文压缩

---

## 📂 项目结构

```
ai-partner/
├── main.py              # FastAPI 主服务
├── mcp_server.py        # MCP 协议服务
├── console.py           # Web 控制台（8643）
├── config.yaml          # 配置文件
├── init.json            # 初始知识
├── modules/
│   ├── api/             # 路由 + 中间件
│   ├── memory/          # 记忆系统（存储/向量/提炼/Session）
│   ├── persona/         # 人设 Prompt
│   ├── security/        # 安全检查
│   ├── skills/          # 技能提炼器
│   └── wecom/           # 企业微信接入
└── data/                # 运行时数据（自动生成）
```

---

## 🔒 安全

- API Key 通过环境变量设置，不写死在代码中
- 危险指令过滤（`rm -rf` 等被拦截）
- 企业微信消息 AES 加密传输

---

## 📝 License

MIT
