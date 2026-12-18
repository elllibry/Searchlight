"""Локальный поиск по нормализованным векторам multilingual-e5-small."""
from functools import lru_cache
from pathlib import Path
import numpy as np

ROOT = Path(__file__).parent / 'models'
MIN_SCORE = 0.80


def available():
    return all((ROOT / f).is_file() for f in ('tokenizer.json', 'e5.onnx'))


@lru_cache(maxsize=1)
def encoder():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(str(ROOT / 'tokenizer.json'))
    tok.enable_truncation(max_length=512)
    session = ort.InferenceSession(str(ROOT / 'e5.onnx'), providers=['CPUExecutionProvider'])
    return tok, session


def embed(text, prefix):
    tok, session = encoder()
    seq = tok.encode(prefix + ': ' + text)
    inputs = {'input_ids': seq.ids, 'attention_mask': seq.attention_mask,
              'token_type_ids': seq.type_ids}
    feed = {x.name: np.array([inputs[x.name]], dtype=np.int64) for x in session.get_inputs()}
    hidden = session.run(None, feed)[0][0]
    vector = np.average(hidden, axis=0, weights=seq.attention_mask)
    return (vector / np.linalg.norm(vector)).astype('<f4')


def search(con, question, rows, limit=3, threshold=MIN_SCORE):
    if not rows or not question.strip():
        return []
    query = embed(question, 'query')
    vectors, updates = [], []
    for row in rows:
        blob = row['e5']
        if blob is None:
            blob = embed(row['body'], 'passage').tobytes()
            if isinstance(row, dict):
                row['e5'] = blob
            updates.append((blob, row['rowid'], row['body']))
        vectors.append(np.frombuffer(blob, dtype='<f4'))
    if updates:
        with con:
            con.executemany('UPDATE chunks SET e5=? WHERE rowid=? AND body=?', updates)
    # Для единичных векторов скалярное произведение равно косинусному сходству.
    scores = np.einsum('ij,j->i', np.stack(vectors), query)
    if not np.isfinite(scores).all():
        raise ValueError('Некорректные векторы E5')
    return [dict(rows[i], similarity=float(scores[i])) for i in np.argsort(-scores)[:limit]
            if scores[i] >= threshold]
