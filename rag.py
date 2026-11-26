"""本地检索：分块 + 纯标准库 TF-IDF。

不依赖任何付费 API、不依赖 sklearn，离线可跑。
中文分词策略：二字词（bigram）+ 字母数字词，过滤停用词。
单字噪音太大（例如“公司”“算”会让无关问题也命中），所以不用单字。
要换向量检索时只改这里即可。
"""
import math
import re
from collections import Counter
from dataclasses import dataclass, field

CHUNK_SIZE = 500
CHUNK_OVERLAP = 100
MIN_SCORE = 0.05  # 低于此相关度的片段视为不相关

# 中文停用二字词 + 英文停用词：这些词不带区分信息
STOPWORDS = {
    "怎么", "什么", "多少", "如何", "请问", "一下", "告诉", "知道",
    "公司", "我们", "你们", "他们", "这个", "那个", "这里", "那里",
    "可以", "应该", "需要", "是否", "还是", "或者", "以及", "然后",
    "how", "what", "many", "much", "does", "is", "are", "the", "a", "an",
    "of", "to", "in", "on", "for", "after", "please", "tell", "me",
}


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """按字符切块，保留 overlap，避免答案被切断在边界上。"""
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end])
        if end >= len(text):
            break
        start = end - overlap
    return chunks


_TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[\u4e00-\u9fff]")


def tokenize(text: str) -> list[str]:
    """二字词 + 字母数字词，去停用词。"""
    chars = _TOKEN_RE.findall(text.lower())
    tokens = [c for c in chars if not ("\u4e00" <= c <= "\u9fff")]
    cjk = [c for c in chars if "\u4e00" <= c <= "\u9fff"]
    tokens += [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)]
    return [t for t in tokens if t not in STOPWORDS]


@dataclass
class Chunk:
    doc: str          # 来源文件名
    text: str
    tokens: Counter = field(default_factory=Counter)


class TfIdfIndex:
    def __init__(self):
        self.chunks: list[Chunk] = []
        self.doc_freq: Counter = Counter()
        self.n_docs = 0

    def add_document(self, doc_name: str, text: str) -> int:
        n = 0
        for piece in chunk_text(text):
            tokens = Counter(tokenize(piece))
            self.chunks.append(Chunk(doc=doc_name, text=piece, tokens=tokens))
            for tok in tokens:
                self.doc_freq[tok] += 1
            n += 1
        self.n_docs = len(self.chunks)
        return n

    def clear(self):
        self.chunks = []
        self.doc_freq = Counter()
        self.n_docs = 0

    def _idf(self, tok: str) -> float:
        return math.log((self.n_docs + 1) / (self.doc_freq.get(tok, 0) + 0.5)) + 1.0

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        """返回 [{doc, text, score}]，按分数从高到低；低于 MIN_SCORE 的不要。"""
        if not self.chunks:
            return []
        q = Counter(tokenize(query))
        if not q:
            return []
        # TF-IDF 加权余弦：查询向量和文档向量都带 idf 权重，分数落在 [0, 1]
        q_norm = math.sqrt(sum((v * self._idf(t)) ** 2 for t, v in q.items()))
        scored = []
        for ch in self.chunks:
            dot = 0.0
            for tok, qv in q.items():
                if tok in ch.tokens:
                    dot += qv * ch.tokens[tok] * self._idf(tok) ** 2
            if dot <= 0:
                continue
            c_norm = math.sqrt(
                sum((v * self._idf(t)) ** 2 for t, v in ch.tokens.items())
            )
            score = dot / (q_norm * c_norm + 1e-9)
            if score >= MIN_SCORE:
                scored.append((score, ch))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {"doc": ch.doc, "text": ch.text, "score": round(s, 4)}
            for s, ch in scored[:top_k]
        ]
