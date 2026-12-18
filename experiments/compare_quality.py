"""Сверка двух JSONL от repeat_multipage.py --extended. Эталоны доступны только здесь."""
import argparse
import json
from pathlib import Path
import re
from statistics import median

from .multipage_eval import CASES


EXTRA = [
    [(178, 'Альбер Камю', 'Первое употребление выражения в 1946 году, Альбер Камю.')],
    [(20, 'TIM1_CCER', 'TIM1_CR1, TIM1_PSC, TIM1_CCMR2 и TIM1_CCER с назначениями.')],
    [(190, 'базовых тезисов', 'Пять тезисов о диалоге, культурном ядре, ценностях, общностях и формах цивилизации.')],
    [(14, 'HSE', 'Кварцевый резонатор 4–16 МГц или внешние импульсы, скважность 0,5 и OSC_IN.')],
]
REFERENCES = [r for _,r in CASES] + EXTRA


def read(path):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    if len(rows) != len(REFERENCES):
        raise ValueError(f'Ожидалось {len(REFERENCES)} вопросов в {path}')
    for row in rows:
        if not row['answer'].strip():
            raise ValueError('Пустой ответ')
        for idx, page in re.findall(r'\[(\d+) · стр\. (\d+)\]', row['answer']):
            if not 1 <= int(idx) <= len(row['pages']) or row['pages'][int(idx)-1] != int(page):
                raise ValueError('Неверная привязка ссылки к странице')
    return rows


def metrics(rows):
    full = on_target = total = 0
    for row, refs in zip(rows, REFERENCES):
        targets = {p for p, _, _ in refs}
        full += targets.issubset(row['pages'])
        on_target += sum(p in targets for p in row['pages'])
        total += len(row['pages'])
    return [f'{full}/{len(rows)}', str(total), f'{on_target}/{total} ({on_target/total:.1%})',
            f"{median(r['seconds'] for r in rows):.2f}", f"{median(r['seconds'] for r in rows[:8]):.2f}"]


def report(before, after):
    if [q['question'] for q in before] != [q['question'] for q in after]:
        raise ValueError('Состав или порядок вопросов различается')
    labels = ['Найдены все целевые страницы', 'Всего фрагментов в выдаче',
              'Фрагменты с целевых страниц', 'Медиана времени, с', 'Медиана для восьми сложных вопросов, с']
    print('# Searchlight · сравнение ответов Qwen 2.5 7B\n')
    print('Гибридный поиск, температура 0, контекст 8192 токена. По одному прогону каждой версии на копии базы без истории. Время включает поиск и подготовку ответа после загрузки модели. Два перечня получены напрямую из источника.\n')
    print('| Показатель | До | После |\n|---|---:|---:|')
    for label, x, y in zip(labels, metrics(before), metrics(after)):
        print(f'| {label} | {x} | {y} |'.replace('.', ','))
    print('\nДоля фрагментов с целевых страниц характеризует состав выдачи. На других страницах также могут быть полезные сведения. Проверка ссылок сверяет индекс фрагмента и номер страницы. Полноту и смысл ответа оцениваем отдельно. Выборка использована для настройки и не измеряет качество на новых документах.')
    for i, (a,b,refs) in enumerate(zip(before, after, REFERENCES), 1):
        print(f"\n## {i}. {a['question']}\n")
        for p, _, fact in refs:
            print(f'- Стр. {p} — {fact}')
        for label, row in [('До', a),('После', b)]:
            pages = ', '.join(str(v or 'без номера') for v in row['pages'])
            print(f"\n### {label} · {row['seconds']} с\n\n{row['answer'].strip()}\n\nСтраницы в выдаче — {pages}.")


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('before')
    parser.add_argument('after')
    args = parser.parse_args()
    report(read(args.before), read(args.after))
