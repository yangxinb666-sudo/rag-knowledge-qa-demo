# 知识库智能问答 Demo

一个可直接运行的企业知识库问答（RAG）最小可用产品：上传制度文档 → 提问 → 检索原文作答并标注来源，支持流式回答与多轮对话历史。

**这是一个真实可跑的作品，不是截图、不是写在简历上的空话。** 客户问“你做过 RAG 吗”，可以直接发这个仓库链接 + 在线演示。

## 能证明什么

| 客户常问的能力 | 本项目里的对应实现 |
|---|---|
| 文档上传解析 | `.txt` / `.md` / `.pdf` 上传，PDF 用 pypdf 提取文本 |
| 检索增强问答 | 分块（500 字，100 字重叠）+ TF-IDF 检索 top-3，带来源文件与相关度 |
| 流式多轮对话 | SSE 流式输出；会话历史存 SQLite，可续问 |
| 来源追踪 | 每条答案标注来源文档；知识库外的问题明确回答“没有相关内容”，不编造 |
| 接大模型 | 预留 DeepSeek 兼容接口，配 key 即走大模型生成，不配也能跑 |

## 快速开始

```bash
./run.sh
# 打开 http://127.0.0.1:8000
```

手动方式：

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000
```

Python 3.10+ 即可。依赖只有 FastAPI / Uvicorn / pypdf，检索是纯标准库实现，**不需要付费 API、不需要 GPU**。

示例文档在 `sample_docs/`（虚构的“星河科技有限公司”考勤、报销、远程办公制度），上传后可试问：

- 年假有多少天？
- 病假需要什么材料？
- 差旅住宿标准是多少？
- 远程办公怎么申请？

## 接入大模型（可选）

默认不配 key 也能用（本地抽取式回答：直接引用检索到的原文片段）。要生成更自然的总结回答，配置 DeepSeek（或任何 OpenAI 兼容接口）：

```bash
export LLM_API_KEY="sk-xxxx"
export LLM_BASE_URL="https://api.deepseek.com/v1"   # 默认值，可不填
export LLM_MODEL="deepseek-chat"                   # 默认值，可不填
./run.sh
```

**key 只从环境变量读，绝不写进代码或仓库。**

## API 一览

| 接口 | 说明 |
|---|---|
| `GET /` | 前端页面 |
| `GET /api/health` | 状态：文档数、块数、是否接大模型 |
| `POST /api/upload` | 上传 `.txt/.md/.pdf` 并索引（multipart，字段 `file`） |
| `GET /api/docs` | 已索引文档列表 |
| `POST /api/chat` | 问答：`{"question": "...", "session_id": "..."}`，返回答案 + 来源 + mode |
| `GET /api/chat/stream?question=...` | SSE 流式问答 |
| `GET /api/sessions/{id}` | 查看某会话的多轮历史 |

## 测试

```bash
python3 test_demo.py
```

测试会启动真实服务，上传 3 个示例文档 + 1 个 PDF，提 2 个问题并校验来源引用、会话历史、流式输出与“知识库外问题不编造”。2026-11-26 实测：**17/17 通过**（见 `test-run.log`）。

## 项目结构

```
app.py            FastAPI 入口：上传、问答、流式、会话接口
rag.py            分块 + TF-IDF 检索（纯标准库，二字词 + 停用词）
llm.py            可选大模型调用（DeepSeek 兼容，环境变量配 key）
store.py          SQLite 会话历史
static/index.html 单页前端：上传、提问、来源展示
sample_docs/      3 份中文示例制度文档
test_demo.py      端到端测试脚本（标准库实现）
test-run.log      最近一次测试通过的完整日志
```

## 诚实说明（局限）

- 检索用 TF-IDF，不是向量 embedding；文档量上千后建议换 embedding + 向量库。
- 未做部门权限模块（目标订单里有这项，接单时可按客户需求再加，约 1-2 天工作量）。
- 单机 SQLite，未做登录与多租户；生产部署需再加鉴权。
- PDF 仅支持文本型 PDF，扫描件图片型 PDF 需要 OCR，未实现。

## 作者

杨夕（Yang Xi），重庆科技大学软件工程大四，个人接单，全栈开发。
Java / SpringBoot / Vue3 / MySQL / Python，400 元/天，每周可投入 5 天。
