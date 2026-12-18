"""Сравнение генераторов на одинаковых выдержках методички из Searchlight."""
import argparse
import hashlib
import json
import resource
import sqlite3
import time
from pathlib import Path
import rag
from app import indexed_rows

# Один и тот же исходный материал для обеих моделей, без автоматического
# извлечения перечней и без накопления истории между вопросами.
CASES = [
    ('какие регистры обеспечивают работу tim1', [20]),
    ('Какой регистр TIM1 отвечает за предделитель?', [20]),
    ('Чем отличаются TIM1_CCMR2 и TIM1_CCER?', [20]),
    ('что такое hse', [15,14]),
    ('Какой вывод используется для подключения внешнего генератора?', [14]),
    ('Какой блок контролирует корректность работы HSE?', [14,15]),
    ('Какой объём ОЗУ и Flash у STM32F100?', [6]),
    ('напиши мне архитектурные особенности stm', [6]),
    ('Сколько стоит плата на STM32F100?', [6]),
    ('Что сказано о таймере TIM99?', [20]),
]


def excerpts(path, chat):
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True) as src:
        db = sqlite3.connect(':memory:')
        db.row_factory = sqlite3.Row
        src.backup(db)
    rows = indexed_rows(db,chat)
    db.close()
    patterns = {6:['Архитектурные особенности микроконтроллера STM32F100','К основным характеристикам микроконтроллера STM32F100'],
                14:['High Speed External'],15:['переключения CSS'],20:['TIM1_CCMR2']}
    name = next(r['name'] for r in rows if r['page']==6 and patterns[6][0] in r['body'])
    return {p:[next(r for r in rows if r['name']==name and r['page']==p and t in r['body'])
               for t in terms] for p,terms in patterns.items()}


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('model',choices=['1.5B','7B'])
    parser.add_argument('--chat', type=int, default=1)
    parser.add_argument('--structured',action='store_true',help='Применить новую инструкцию для обзора на 7B')
    args = parser.parse_args()
    passages = excerpts(Path(__file__).resolve().parents[1] / 'data.sqlite',args.chat)
    start = time.perf_counter()
    llm = rag.model(args.model)
    load = time.perf_counter()-start
    for question,pages in CASES:
        hits = [h for p in pages for h in passages[p]]
        digest = hashlib.sha256(json.dumps([h['body'] for h in hits]).encode()).hexdigest()
        start = time.perf_counter()
        parts = rag.generate_stream(question,hits,size=args.model,structured=args.structured)
        first = next(parts,'')
        delay = time.perf_counter()-start
        answer = first+''.join(parts)
        duration = time.perf_counter()-start
        print(json.dumps(dict(model=args.model,question=question,pages=pages,context=digest,
              answer=answer,first=round(delay,3),total=round(duration,3),load=round(load,3),
              tokens=len(llm.tokenize(answer.encode(),add_bos=False)),
              peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024**2)),
              ensure_ascii=False),flush=True)


if __name__ == '__main__':
    run()
