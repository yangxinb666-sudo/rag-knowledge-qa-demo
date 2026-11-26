"""知识库智能问答 demo：FastAPI + 本地 TF-IDF 检索 + SQLite 多轮会话。

运行：  ./run.sh          # 或：uvicorn app:app --port 8000
打开：  http://127.0.0.1:8000

没有 LLM key 也能跑：默认走本地抽取式回答（直接引用检索到的原文片段并标注来源）。
配置 LLM_API_KEY 后走大模型生成回答（DeepSeek 兼容协议，见 llm.py）。
"""
import json
import os
import re
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

import llm as llm_mod
import store
from rag import TfIdfIndex

BASE_DIR = Path(__file__).resolve().parent
DOCS_DIR = BASE_DIR / "data" / "docs"
DB_PATH = BASE_DIR / "data" / "history.db"
STATIC_DIR = BASE_DIR / "static"
ALLOWED_EXT = {".txt", ".md", ".pdf"}

app = FastAPI(title="知识库智能问答 demo")
index = TfIdfIndex()
conn = store.connect(str(DB_PATH))


def read_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in {".txt", ".md"}:
        return path.read_text(encoding="utf-8", errors="ignore")
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise ValueError("PDF 需要安装 pypdf：pip install pypdf")
        reader = PdfReader(str(path))
        return "\n".join((p.extract_text() or "") for p in reader.pages)
    raise ValueError("不支持的文件类型：{}（仅支持 .txt/.md/.pdf）".format(ext))


def load_docs() -> int:
    """启动时从 data/docs 重建索引。返回块数。"""
    index.clear()
    total = 0
    if DOCS_DIR.exists():
        for path in sorted(DOCS_DIR.iterdir()):
            if path.suffix.lower() in ALLOWED_EXT and path.is_file():
                try:
                    total += index.add_document(path.name, read_text(path))
                except ValueError as e:
                    print("跳过 {}：{}".format(path.name, e))
    return total


def extractive_answer(question: str, contexts: list[dict]) -> str:
    """无 LLM 时的本地回答：直接引用检索原文，标注来源，不编造。"""
    if not contexts:
        return "知识库里没有相关内容，请换个问法，或上传相关制度文档后再试。"
    parts = ["根据知识库检索到的资料：\n"]
    for c in contexts:
        parts.append("[来源：{}]\n{}\n".format(c["doc"], c["text"]))
    parts.append(
        "\n以上为检索到的原文片段（本地抽取式回答，未接大模型）。"
        "配置 LLM_API_KEY 后可生成更自然的总结回答。"
    )
    return "\n".join(parts)


def answer_question(question: str, history: list[dict]):
    """返回 (answer, sources, mode)。"""
    contexts = index.search(question, top_k=3)
    if llm_mod.llm_configured() and contexts:
        try:
            answer = llm_mod.llm_answer(question, contexts, history)
            return answer, contexts, "llm"
        except Exception as e:
            print("LLM 调用失败，降级为本地回答：{}".format(e))
    return extractive_answer(question, contexts), contexts, "extractive"


class ChatRequest(BaseModel):
    question: str
    session_id: str | None = None
    top_k: int = 3


@app.on_event("startup")
def _startup():
    n = load_docs()
    print("索引已加载：{} 个块".format(len(index.chunks)))


@app.get("/")
def home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    docs = sorted(p.name for p in DOCS_DIR.iterdir()) if DOCS_DIR.exists() else []
    return {
        "status": "ok",
        "docs": docs,
        "chunks": len(index.chunks),
        "llm_configured": llm_mod.llm_configured(),
        "mode": "llm" if llm_mod.llm_configured() else "extractive",
    }


@app.get("/api/docs")
def list_docs():
    docs = sorted(p.name for p in DOCS_DIR.iterdir()) if DOCS_DIR.exists() else []
    return {"docs": docs, "chunks": len(index.chunks)}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, "仅支持 .txt/.md/.pdf，收到 {}".format(ext))
    safe_name = re.sub(r"[^A-Za-z0-9_.\-\u4e00-\u9fff]", "_", file.filename)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    dest = DOCS_DIR / safe_name
    content = await file.read()
    dest.write_bytes(content)
    try:
        n = index.add_document(safe_name, read_text(dest))
    except ValueError as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, str(e))
    return {"doc": safe_name, "chunks_added": n, "total_chunks": len(index.chunks)}


@app.post("/api/chat")
def chat(req: ChatRequest):
    q = (req.question or "").strip()
    if not q:
        raise HTTPException(400, "问题不能为空")
    sid = store.ensure_session(conn, req.session_id)
    history = store.get_history(conn, sid)
    answer, contexts, mode = answer_question(q, history)
    sources = json.dumps([c["doc"] for c in contexts], ensure_ascii=False)
    store.add_message(conn, sid, "user", q)
    store.add_message(conn, sid, "assistant", answer, sources)
    return {"session_id": sid, "answer": answer, "sources": contexts, "mode": mode}


@app.get("/api/chat/stream")
def chat_stream(question: str, session_id: str | None = None):
    """SSE 流式回答：先返回文本片段，最后发一条 sources 事件。"""
    q = (question or "").strip()
    if not q:
        raise HTTPException(400, "问题不能为空")
    sid = store.ensure_session(conn, session_id)
    history = store.get_history(conn, sid)
    contexts = index.search(q, top_k=3)

    def gen():
        full = ""
        if llm_mod.llm_configured() and contexts:
            try:
                for piece in llm_mod.llm_answer_stream(q, contexts, history):
                    full += piece
                    yield "data: {}\n\n".format(json.dumps({"text": piece}, ensure_ascii=False))
            except Exception as e:
                print("LLM 流式调用失败，降级为本地回答：{}".format(e))
                full = ""
        if not full:
            full = extractive_answer(q, contexts)
            for i in range(0, len(full), 60):
                yield "data: {}\n\n".format(json.dumps({"text": full[i:i + 60]}, ensure_ascii=False))
        mode = "llm" if (llm_mod.llm_configured() and contexts) else "extractive"
        sources = json.dumps([c["doc"] for c in contexts], ensure_ascii=False)
        store.add_message(conn, sid, "user", q)
        store.add_message(conn, sid, "assistant", full, sources)
        yield "data: {}\n\n".format(json.dumps(
            {"done": True, "session_id": sid, "mode": mode, "sources": contexts},
            ensure_ascii=False))

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/sessions/{sid}")
def session_history(sid: str):
    return {"session_id": sid, "messages": store.get_history(conn, sid)}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))
