"""
ChromaDB 集成：语义检索与精确匹配。
使用 ChromaDB 内置的 ONNX 跨平台 embedding 函数，无需额外下载模型。
"""
import chromadb
from chromadb.utils import embedding_functions
from modules.memory.store import _load_json, MEMORY_FILE

CHROMA_PATH = "data/chroma_db"

# 使用 ChromaDB 内置的 ONNX 跨平台 embedding（无需额外下载模型）
# 相比 sentence-transformers，ONNX 模式更轻量、无需联网下载
embedding_fn = embedding_functions.ONNXMiniLM_L6_V2()

client = chromadb.PersistentClient(path=CHROMA_PATH)
collection = client.get_or_create_collection(
    "memories",
    embedding_function=embedding_fn
)


def vectorize_and_store(memory_json):
    """将记忆向量化并存入 ChromaDB"""
    memories = memory_json.get("memories", [])
    for mem in memories:
        if mem["status"] == "active":
            collection.upsert(
                ids=[mem["id"]],
                documents=[mem["content"]],
                metadatas=[{"type": mem["type"], "priority": mem["priority"]}]
            )


def sync_chroma():
    """全量同步记忆到 ChromaDB"""
    data = _load_json(MEMORY_FILE)
    vectorize_and_store(data)


def semantic_search(query, top_k=5):
    """基于 ChromaDB 的语义检索"""
    results = collection.query(query_texts=[query], n_results=top_k)
    return results["ids"][0] if results["ids"] else []


def exact_match_search(query):
    """精确关键词匹配"""
    memories = _load_json(MEMORY_FILE)["memories"]
    return [m for m in memories if m["status"] == "active" and query.lower() in m["content"].lower()]
