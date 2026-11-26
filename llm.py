"""可选的大模型调用：DeepSeek 兼容的 OpenAI 协议。

不配置 key 时不调用，直接走本地抽取式回答（见 app.py）。
key 只从环境变量读，绝不写进代码或仓库：
    LLM_API_KEY / LLM_BASE_URL / LLM_MODEL
示例（DeepSeek）：
    export LLM_API_KEY="sk-xxxx"
    export LLM_BASE_URL="https://api.deepseek.com/v1"
    export LLM_MODEL="deepseek-chat"
"""
import json
import os
import urllib.request


def llm_configured() -> bool:
    return bool(os.environ.get("LLM_API_KEY"))


def _messages(question, contexts, history):
    ctx = "\n\n".join(
        "[来源：{}]\n{}".format(c["doc"], c["text"]) for c in contexts
    )
    system = (
        "你是公司内部知识库问答助手。只能依据下面提供的检索资料回答问题，"
        "不要编造资料里没有的内容；资料里没有答案时直接说“知识库里没有相关内容”。"
        "回答用中文，简洁。涉及具体数字、制度条款时，在句末标注来源，"
        "格式为 [来源：文件名]。"
    )
    messages = [{"role": "system", "content": system}]
    for m in history[-6:]:
        messages.append({"role": m["role"], "content": m["content"]})
    messages.append({
        "role": "user",
        "content": "检索资料：\n{}\n\n问题：\n{}".format(ctx, question),
    })
    return messages


def _request(messages, stream):
    base = os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "deepseek-chat")
    key = os.environ["LLM_API_KEY"]
    return urllib.request.Request(
        "{}/chat/completions".format(base),
        data=json.dumps(
            {"model": model, "messages": messages, "temperature": 0.2, "stream": stream}
        ).encode(),
        headers={"Authorization": "Bearer {}".format(key), "Content-Type": "application/json"},
        method="POST",
    )


def llm_answer(question: str, contexts: list[dict], history: list[dict]) -> str:
    """带检索上下文的多轮问答。返回纯文本答案。"""
    req = _request(_messages(question, contexts, history), stream=False)
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read())
    return data["choices"][0]["message"]["content"].strip()


def llm_answer_stream(question: str, contexts: list[dict], history: list[dict]):
    """流式生成回答，逐段 yield 文本增量（SSE 用）。"""
    req = _request(_messages(question, contexts, history), stream=True)
    with urllib.request.urlopen(req, timeout=120) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="ignore").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                delta = json.loads(payload)["choices"][0]["delta"].get("content", "")
            except (KeyError, ValueError, IndexError):
                continue
            if delta:
                yield delta
