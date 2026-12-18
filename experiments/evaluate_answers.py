"""Проверка потокового маршрута на временной базе. Запуск python -m experiments.evaluate_answers."""
import io
import json
import re
import tempfile

from unittest.mock import patch
from app import app
from .benchmark import cases, unknown


def check(i,question,answer,notice,ids):
    refused = bool(re.search("недостаточно данных|совпадений нет|не указан|нет сведений|нет информации",answer+" "+notice,re.I))
    if i == 0:
        return refused
    if i not in ids or refused:
        return False
    if i == 7 and ('ежедневно' in answer.lower() or 'будн' not in answer.lower()):
        return False
    if i==5 and "администратор" in answer.lower():
        return False
    pattern = {3:"E403",4:"E507"}.get(i,keys[i-1]) if question==cases[i-1][2] else keys[i-1]
    return bool(re.search(pattern,answer,re.I))

# Все ожидаемые части должны быть в ответе, эталонный источник — в выдаче.
keys = ['14', 'истеч|ист[её]к|законч', 'прав|разреш|доступ', 'мест|пространств|диск',
        'ссыл|письм', '15', '18', '20', 'csv', 'администратор', 'воскресен', 'sms|смс']


def run():
    with tempfile.TemporaryDirectory() as tmp, patch.dict(app.config, DATABASE=tmp+'/test.sqlite'):
        client = app.test_client()
        files = [(io.BytesIO(t.encode()), f'{i:02}.txt') for i,(t,*_) in enumerate(cases,1)]
        url = client.post('/',data={'file':files}).location
        import sqlite3
        with sqlite3.connect(app.config['DATABASE']) as con:
            for i,question in [(i,q) for i,(_,a,b) in enumerate(cases,1) for q in (a,b)] + [(0,q) for q in unknown]:
                con.execute('DELETE FROM turns')
                con.commit()
                response = client.post(url,data=dict(question=question,mode='hybrid'),
                    headers={'Accept':'application/x-ndjson'})
                events = [json.loads(line) for line in response.data.splitlines()]
                assert events[-1]['done']
                answer,notice,sources = con.execute('SELECT answer,notice,sources FROM turns').fetchone()
                assert answer == ''.join(e.get('text','') for e in events)
                ids = [int(s['name'][:2]) for s in json.loads(sources)]
                ok = check(i,question,answer,notice,ids)
                print(json.dumps(dict(question=question,target=i,ids=ids,answer=answer or notice,ok=ok),ensure_ascii=False),flush=True)


if __name__ == '__main__':
    run()
