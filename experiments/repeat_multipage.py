"""Прогон через HTTP-маршрут. В поиск передаётся только исходный вопрос."""
from pathlib import Path
import json
import sqlite3
import time
import tempfile
from unittest.mock import patch
from app import app
from .multipage_eval import CASES
import rag


def run(chat=1, size='7B', extended=False):
    uri=Path(app.config['DATABASE']).resolve().as_uri()+'?mode=ro'
    with tempfile.TemporaryDirectory() as tmp, patch.dict(app.config,DATABASE=tmp+'/test.sqlite'):
        with sqlite3.connect(uri,uri=True) as src, sqlite3.connect(app.config['DATABASE']) as con:
            src.backup(con)
            client=app.test_client()
            engine = rag.model(size)
            if size == 'qwen3.5:2b':
                engine.create_chat_completion([dict(role='user',content='Ответь ОК')],0,8)
            cases = [(chat, question) for question,_ in CASES]
            if extended:
                cases.extend([
                    (2, 'когда и кто впервые употребил выражение столкновение цивилизаций'),
                    (1, 'какие регистры обеспечивают работу tim1'),
                    (2, 'современная версия цивилизационного подхода'),
                    (1, 'что такое hse'),
                ])
            for chat, question in cases:
                con.execute('DELETE FROM turns WHERE chat_id=?',(chat,))
                con.commit()
                start=time.perf_counter()
                response=client.post(f'/chat/{chat}',data=dict(question=question,mode='hybrid',size=size),
                                     headers={'Accept':'application/x-ndjson'})
                events=[json.loads(line) for line in response.data.splitlines()]
                assert events[-1]['done']
                duration=time.perf_counter()-start
                answer,notice,hits,mode=con.execute('SELECT answer,notice,sources,mode FROM turns WHERE chat_id=?',(chat,)).fetchone()
                hits=json.loads(hits)
                assert mode=='hybrid' and answer==''.join(e.get('text','') for e in events)
                print(json.dumps(dict(question=question,parts=events[0].get('parts'),pages=[r['page'] for r in hits],
                     fragments=[h['body'] for h in hits],answer=answer or notice,
                     seconds=round(duration,2)),ensure_ascii=False),flush=True)


if __name__=='__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--size',default='7B')
    parser.add_argument('--extended',action='store_true')
    args=parser.parse_args()
    run(size=args.size, extended=args.extended)
