"""端到端测试：启动服务 → 上传 3 个示例文档 + 1 个 PDF → 提 2 个问题 → 校验来源引用与会话历史。

只用标准库。用法：
    python3 test_demo.py
退出码 0 = 全部通过。
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

BASE = "http://127.0.0.1:8765"
HERE = os.path.dirname(os.path.abspath(__file__))
VENV_PY = os.path.join(HERE, ".venv", "bin", "python")
SAMPLES = ["考勤与请假制度.md", "报销制度.md", "远程办公与保密制度.md"]

passed = []
failed = []


def check(name, ok, detail=""):
    (passed if ok else failed).append(name)
    print(("PASS  " if ok else "FAIL  ") + name + ("  -- " + detail if detail else ""))


def http_json(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def upload_file(path, filename):
    boundary = uuid.uuid4().hex
    with open(path, "rb") as f:
        content = f.read()
    body = (
        b"--" + boundary.encode() + b"\r\n"
        b'Content-Disposition: form-data; name="file"; filename="' + filename.encode() + b'"\r\n'
        b"Content-Type: application/octet-stream\r\n\r\n"
        + content + b"\r\n--" + boundary.encode() + b"--\r\n"
    )
    req = urllib.request.Request(
        BASE + "/api/upload", data=body, method="POST",
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def make_pdf(text: str) -> bytes:
    """生成一个带正确 xref 的最小文本 PDF（英文内容，供 pypdf 提取测试）。"""
    stream = "BT /F1 14 Tf 72 720 Td ({}) Tj ET".format(text).encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        out += "{} 0 obj\n".format(i).encode() + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += "xref\n0 {}\n".format(len(objs) + 1).encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += "{:010d} 00000 n \n".format(off).encode()
    out += (
        "trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{}\n%%EOF\n".format(
            len(objs) + 1, xref_pos
        ).encode()
    )
    return bytes(out)


def wait_health(timeout=30):
    for _ in range(timeout * 2):
        try:
            d = http_json("GET", "/api/health")
            if d.get("status") == "ok":
                return d
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("服务未在 30 秒内启动")


def main():
    # 清理旧数据，保证测试可重复
    data_dir = os.path.join(HERE, "data")
    shutil.rmtree(data_dir, ignore_errors=True)
    os.makedirs(os.path.join(data_dir, "docs"), exist_ok=True)

    env = dict(os.environ)
    env.pop("LLM_API_KEY", None)  # 强制走本地抽取式回答
    proc = subprocess.Popen(
        [VENV_PY, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "8765"],
        cwd=HERE, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        health = wait_health()
        check("服务启动 /api/health", True, "chunks={}".format(health["chunks"]))
        check("默认无 LLM，走本地抽取式", health["llm_configured"] is False)

        for name in SAMPLES:
            r = upload_file(os.path.join(HERE, "sample_docs", name), name)
            check("上传 " + name, r.get("chunks_added", 0) >= 1,
                  "新增 {} 个块".format(r.get("chunks_added")))

        pdf_path = os.path.join(HERE, "data", "test.pdf")
        with open(pdf_path, "wb") as f:
            f.write(make_pdf("Annual leave is 10 days after 5 years of service."))
        r = upload_file(pdf_path, "test.pdf")
        check("上传 PDF 并提取文本", r.get("chunks_added", 0) >= 1)

        # 问题 1：年假
        r1 = http_json("POST", "/api/chat", {"question": "年假有多少天？"})
        src1 = [s["doc"] for s in r1["sources"]]
        check("Q1 年假多少天：命中来源文档",
              "考勤与请假制度.md" in src1, "sources={}".format(src1))
        check("Q1 答案引用了原文数字",
              "10" in r1["answer"] and "年假" in r1["answer"])
        check("Q1 返回 mode=extractive", r1["mode"] == "extractive")
        sid = r1["session_id"]
        check("Q1 返回 session_id", bool(sid))

        # 问题 2：同一会话多轮
        r2 = http_json("POST", "/api/chat",
                       {"question": "那病假需要什么材料？", "session_id": sid})
        src2 = [s["doc"] for s in r2["sources"]]
        check("Q2 多轮：命中来源文档",
              "考勤与请假制度.md" in src2, "sources={}".format(src2))
        check("Q2 答案提到诊断证明", "诊断证明" in r2["answer"])
        hist = http_json("GET", "/api/sessions/" + sid)
        check("会话历史保存 4 条消息",
              len(hist["messages"]) == 4,
              "实际 {} 条".format(len(hist["messages"])))

        # 流式接口
        url = BASE + "/api/chat/stream?" + urllib.parse.urlencode(
            {"question": "差旅住宿标准是多少？", "session_id": sid})
        chunks, done = [], None
        with urllib.request.urlopen(url, timeout=30) as resp:
            for raw in resp:
                line = raw.decode("utf-8", errors="ignore").strip()
                if line.startswith("data:"):
                    d = json.loads(line[5:])
                    if "text" in d:
                        chunks.append(d["text"])
                    if d.get("done"):
                        done = d
        joined = "".join(chunks)
        check("SSE 流式返回文本", len(joined) > 20, "共 {} 字".format(len(joined)))
        check("SSE 结束事件带来源",
              bool(done) and "报销制度.md" in [s["doc"] for s in done["sources"]])

        # PDF 检索
        r3 = http_json("POST", "/api/chat",
                       {"question": "How many days of annual leave after 5 years?"})
        check("PDF 内容可检索",
              "test.pdf" in [s["doc"] for s in r3["sources"]])

        # 无关问题不编造
        r4 = http_json("POST", "/api/chat", {"question": "公司股票期权怎么算？"})
        check("知识库外问题明确说没有",
              "没有相关内容" in r4["answer"])
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    print("\n通过 {} / {}，失败 {} 项".format(
        len(passed), len(passed) + len(failed), len(failed)))
    if failed:
        print("失败项：" + "、".join(failed))
        sys.exit(1)
    print("全部通过")


if __name__ == "__main__":
    main()
