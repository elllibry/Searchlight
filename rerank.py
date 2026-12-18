"""Дополнительная проверка пар вопрос–фрагмент в гибридном режиме."""
from functools import lru_cache
import re
import numpy as np
import rag
import semantic

ROOT = semantic.ROOT


@lru_cache(maxsize=1)
def encoder():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(str(ROOT / 'rank.json'))
    tok.enable_truncation(max_length=512)
    session = ort.InferenceSession(str(ROOT / 'rank.onnx'), providers=['CPUExecutionProvider'])
    return tok, session


def score(query, body):
    tok, session = encoder()
    seq = tok.encode(query, body)
    data = dict(input_ids=seq.ids, attention_mask=seq.attention_mask, token_type_ids=seq.type_ids)
    feed = {x.name: np.array([data[x.name]], dtype=np.int64) for x in session.get_inputs()}
    return float(session.run(None,feed)[0].flat[0])


def codes(text):
    return set(re.findall(r'\b[a-z]{1,6}[-_]?\d{3,}\b', text.lower()))


def hybrid(con, query, rows):
    requested = codes(query)
    if requested:
        rows = [r for r in rows if requested.intersection(codes(r['body']))]
    if not rows:
        return []
    lexical = rag.search(query, rows, limit=8)
    dense = semantic.search(con, query, rows, limit=10, threshold=.74)
    if not lexical and (not dense or dense[0]['similarity'] < semantic.MIN_SCORE):
        return []
    base = rag.fuse(lexical[:3], [r for r in dense if r['similarity'] >= semantic.MIN_SCORE][:3])
    if not (ROOT/'rank.onnx').exists() or not (ROOT/'rank.json').exists():
        return clean_ranked(base)
    pool = rag.fuse(lexical,dense,limit=12)
    if len(pool)<2:
        return clean_ranked(base)
    ranked = sorted([(score(query,h['body']),h) for h in pool], key=lambda pair:-pair[0])
    if ranked[0][0] < -5:
        return clean_ranked(base)
    # Сохраняем лидера RRF и дополняем независимой оценкой пар.
    best = [base[0]]
    for value, hit in ranked:
        if hit['rowid'] != best[0]['rowid'] and value >= ranked[0][0]-2:
            best.append(hit)
    return clean_ranked(best)[:3]


def navigation(text):
    """Отличаем строки содержания с отточиями от заголовков в тексте."""
    return bool(re.search(r'(?:\.{5,}|…{3,})\s*\d+', text))


def distinct(hits):
    """Убираем повторные извлечения одной страницы, сохраняя различающиеся числа."""
    selected = []
    fingerprints = []
    for hit in hits:
        words = hit['body'].split()
        page = hit.get('page')
        if page and words and words[0] in {str(page),str(page-1)}:
            words = words[1:]
        signature = (hit.get('name'), tuple(words))
        if signature not in fingerprints:
            selected.append(hit)
            fingerprints.append(signature)
    return selected


def clean_ranked(hits):
    unique = distinct(hits)
    content = [h for h in unique if not navigation(h['body'])]
    return content or unique
