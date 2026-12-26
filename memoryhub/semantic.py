"""只接受单次明确选择的公开查询与公开样本。"""
from contextlib import closing
import http.client
import json
import math
import os
import re

from .core import clean, digest


def embeddings(inputs):
    key = os.environ.get("SILICONFLOW_EMBEDDING_API_KEY", "")
    if not re.fullmatch(r"[A-Za-z0-9]{2}-[A-Za-z0-9_-]{24,96}", key):
        raise ValueError()
    body = json.dumps({"model": "BAAI/bge-m3", "input": inputs}).encode()
    with closing(http.client.HTTPSConnection("api.siliconflow.cn", timeout=12)) as client:
        client.request("POST", "/v1/embeddings", body,
                       {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise ValueError()
        raw = response.read(1048577)
        if len(raw) > 1048576:
            raise ValueError()
        items = sorted(json.loads(raw)["data"], key=lambda r: r["index"])
    if [r["index"] for r in items] != list(range(len(inputs))):
        raise ValueError()
    for row in items:
        v = row["embedding"]
        if (len(v) != 1024 or not all(type(x) in (int, float) and math.isfinite(x) for x in v)
                or not any(v) or not math.isfinite(norm := math.hypot(*v))):
            raise ValueError()
        yield [x/norm for x in v]


def related(query, text):
    lines = [(n, t) for n, t in enumerate(clean(text).splitlines(), 1) if t.strip()]
    if not 1 <= len(lines) <= 12 or max(len(t) for _, t in lines) > 512:
        raise ValueError()
    q, *vectors = embeddings([clean(query)] + [t for _, t in lines])
    found = []
    for (number, value), v in zip(lines, vectors, strict=True):
        score = sum(x*y for x, y in zip(q, v, strict=True))
        if score >= 0.45:
            found.append(dict(source="public.md", line=number, score=round(score, 4),
                              sha256=digest(text.encode()), text=value))
    return sorted(found, key=lambda x: -x["score"])[:5]
