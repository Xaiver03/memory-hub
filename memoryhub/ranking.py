"""本地排名。只处理调用方已授权的语料，外部相似度仅能标记已核对的公开行。"""
import re
import time

from . import core

_TOKENS = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
_FILLER = re.compile("为什么|请问|如何|应该|是否|怎么|什么|哪些|可以|怎样|的|了|吗")
_STOP = frozenset("a an and are can do for how i in is of on or the to we what with".split())
_MAX_SNIPPET = 640


def _terms(query):
    # 用重叠汉字对支持未分词的短句。过长的查询只走原文匹配，防止每行反复扫描。
    terms = {}
    for word in _TOKENS.findall(_FILLER.sub(" ", query)):
        if word.isascii():
            if word not in _STOP:
                terms[word] = None
        else:
            for i in range(len(word)-1):
                terms[word[i:i+2]] = None
    return tuple(terms) if 2 <= len(terms) <= 32 else ()


def _phrase(term):
    # 英文单词不能命中另一个单词内部，中文与英文相邻时仍视为边界。
    left = r"(?<![a-z0-9])" if term[0].isascii() and term[0].isalnum() else ""
    right = r"(?![a-z0-9])" if term[-1].isascii() and term[-1].isalnum() else ""
    return re.compile(left + re.escape(term) + right)


def _public_scores(rows, sha):
    scores = {}
    for index, row in enumerate(rows):
        if index >= 12:
            break
        if not isinstance(row, dict) or row.get("source") != "public.md" or row.get("sha256") != sha:
            continue
        n, text, score = row.get("line"), row.get("text"), row.get("score")
        if (type(n) is int and n > 0 and isinstance(text, str) and 1 <= len(text) <= 512
                and text.strip() and type(score) in (float, int) and .45 <= score <= 1):
            scores[n, text] = max(scores.get((n, text), 0), score)
    return scores


class _Query:
    def __init__(self, query):
        if not isinstance(query, str) or not query.strip() or len(query) > 512:
            raise core.Problem("请输入 1 到 512 字的查询")
        self.query = core.clean(query).strip().casefold()
        self.exact = _phrase(self.query)
        self.terms = [(t, _phrase(t)) for t in _terms(self.query)]

    def possible(self, folded):
        return (self.query in folded or bool(self.terms) and
                sum(t in folded for t, _ in self.terms) * 5 >= len(self.terms) * 3)

    def score(self, folded, similarity=0):
        # 三档分值留出间隔，使新鲜度和优先级无法让部分匹配超过原文命中。
        if self.query in folded and (m := self.exact.search(folded)):
            return 3 + .3*similarity, "hybrid" if similarity else "exact", m.start(), len(self.query)
        if self.terms:
            found = [m for t, pat in self.terms if t in folded and (m := pat.search(folded))]
            coverage = len(found)/len(self.terms)
            if coverage >= .6:
                left = min(m.start() for m in found)
                span = max(m.end() for m in found) - left
                if span <= _MAX_SNIPPET:
                    return 2 + .4*coverage + .3*similarity, "hybrid" if similarity else "lexical", left, span
        if similarity:
            return 1 + similarity, "semantic", 0, 0
        return None


def _position(text, pos):
    # casefold 可将单个字符展开为多字符。标题命中时从正文开头展示。
    length = len(text) if text.isascii() else len(text.casefold())
    if pos >= length:
        return 0
    if length != len(text):
        for i, letter in enumerate(text):
            pos -= len(letter.casefold())
            if pos < 0:
                return i
    return pos


def _clip(text, pos, span, width):
    if len(text) <= width:
        return text, pos
    margin = min(80, max(0, (width-span)//2))
    start = max(0, min(pos-margin, len(text)-width))
    return text[start:start+width], pos-start


def _eligible(item, now):
    return (item.get("status") == "accepted" and item.get("published") is True
            and item.get("expired") is False and item.get("stale") is False
            and type(item.get("expires")) is int and (item["expires"] == 0 or item["expires"] > now))


def rank(query, blocks, items, *, semantic=(), budget=1800, limit=8, now=None):
    """按来源选最佳命中后去重。budget 只计算正文字符，不估算 token 或 JSON 开销。"""
    if type(budget) is not int or not 1 <= budget <= 8192 or type(limit) is not int or not 1 <= limit <= 20:
        raise core.Problem("正文预算应为 1 到 8192 字，返回条数应为 1 到 20")
    q = _Query(query)
    if now is None:
        now = int(time.time())
    top = []

    def offer(source, number, text, sha, match, item=None):
        score, kind, pos, span = match
        if item is not None:
            age = max(0, now-item["updated"])/86400
            score += .03*item["priority"] + .08/(1 + age/90)
        score = round(score, 6)
        if len(top) == limit and score <= top[-1][0]["score"]:
            return
        snippet, pos = _clip(text, _position(text, pos), span, _MAX_SNIPPET)
        key = " ".join(snippet.casefold().split())
        for i, (hit, old, *_) in enumerate(top):
            if key == old or hit["source"] == source:
                if score <= hit["score"]:
                    return
                top.pop(i)
                break
        hit = dict(source=source, line=number, sha256=sha, text=snippet, score=score, match=kind)
        if item is not None:
            hit.update(id=item["id"], evidence_sha256=item["sha256"])
        top.append((hit, key, pos, span))
        top.sort(key=lambda candidate: -candidate[0]["score"])
        del top[limit:]

    for source, text in blocks:
        sha = core.digest(text.encode())
        hints = _public_scores(semantic, sha) if source == "public.md" else {}
        if not hints and not q.possible(text.casefold()):
            continue
        best = None
        for n, value in enumerate(text.splitlines(), 1):
            score = q.score(value.casefold(), hints.get((n, value), 0))
            if score and (not best or score[0] > best[0][0]):
                best = score, n, value
                if not hints and score[1] == "exact":
                    break
        if best:
            match, n, value = best
            offer(source, n, value, sha, match)

    for item in items:
        if not _eligible(item, now):
            continue
        text = item["text"]
        match = q.score((text + "\n" + item["topic"]).casefold())
        if match:
            offer("memory/" + item["id"] + "@" + item["source"], 1, text,
                  core.digest(text.encode()), match, item)
    hits = []
    for hit, _, pos, span in top:
        hit["text"], _ = _clip(hit["text"], pos, span, budget)
        hits.append(hit)
        budget -= len(hit["text"])
        if not budget:
            break
    return hits
