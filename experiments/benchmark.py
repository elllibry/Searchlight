"""Демонстрационный эксперимент с одной эталонной записью для каждого вопроса."""
import sqlite3
from pathlib import Path
import rag
import semantic

# Фрагмент, прямой вопрос, перефразировка
cases = [
    ('Резервные копии хранятся 14 дней.', 'Сколько дней хранятся резервные копии?', 'Как долго доступны бэкапы?'),
    ('Ошибка E401 означает истечение срока действия токена.', 'Что означает E401?', 'Почему перестал действовать ключ авторизации?'),
    ('Ошибка E403 возникает при отсутствии прав доступа.', 'Что означает E403?', 'Какой код появляется, если у меня нет разрешения?'),
    ('Ошибка E507 указывает на нехватку дискового пространства.', 'Что означает E507?', 'Какой код появится, если накопитель заполнен?'),
    ('Для сброса пароля перейдите по ссылке из письма.', 'Как сбросить пароль?', 'Забыл секретную комбинацию для входа. Что делать?'),
    ('Размер загружаемого файла ограничен 15 МБ.', 'Какой максимальный размер файла?', 'Сколько мегабайт можно отправить за раз?'),
    ('Служба поддержки работает по будням с 9 до 18 часов.', 'Когда работает служба поддержки?', 'В какое время можно связаться со специалистами?'),
    ('Сеанс завершается через 20 минут бездействия.', 'Когда завершается сеанс?', 'Через сколько меня автоматически выкинет, если ничего не нажимать?'),
    ('Экспорт отчётов доступен в формате CSV.', 'В каком формате доступен экспорт отчётов?', 'Какое расширение у выгруженной сводки?'),
    ('Для восстановления данных отправьте заявку администратору.', 'Кому отправить заявку на восстановление данных?', 'К кому обратиться, чтобы вернуть потерянные файлы?'),
    ('Плановое обслуживание сервера проводится по воскресеньям.', 'Когда проводится обслуживание сервера?', 'В какой день недели проходят технические работы?'),
    ('При смене адреса электронной почты требуется подтверждение по SMS.', 'Как подтвердить смену почты?', 'Можно ли поменять email без сообщения на телефон?'),
]
unknown = ['Какая столица Бразилии?', 'Когда начинается обед?', 'Какова стоимость подписки?',
           'Сколько дней длится отпуск?', 'Какой размер экрана у компьютера?', 'Что означает ошибка E999?']


def run():
    con = sqlite3.connect(':memory:')
    con.row_factory = sqlite3.Row
    con.execute('CREATE TABLE chunks(body TEXT, terms TEXT, e5 BLOB)')
    for body, *_ in cases:
        con.execute('INSERT INTO chunks VALUES (?,?,?)',
                    (body, ' '.join(rag.tokens(body)), semantic.embed(body,'passage').tobytes()))
    rows = con.execute('SELECT rowid,* FROM chunks').fetchall()
    results = []
    for i, (_, direct, paraphrase) in enumerate(cases, 1):
        for q in (direct, paraphrase):
            results.append((q,i))
    results.extend((q,None) for q in unknown)
    methods = ['BM25','E5','Гибрид']
    stats = [[0]*3 for _ in methods]
    details = ''
    for q, target in results:
        a = rag.search(q, rows)
        b = semantic.search(con,q,rows)
        details += f'<tr><td>{q}</td><td>{target or "нет"}</td>'
        for counts, hits in zip(stats, (a,b,rag.fuse(a,b))):
            ids = [h['rowid'] for h in hits]
            counts[0] += target in ids[:1]
            counts[1] += target in ids
            counts[2] += target is None and not ids
            ok = target in ids if target else not ids
            details += f'<td class="{"yes" if ok else "no"}">{", ".join(map(str,ids)) or "—"}</td>'
        details += '</tr>'
    html = """<!doctype html><meta charset=utf-8><title>Сравнение поиска</title>
<style>body{max-width:950px;margin:40px auto;font:16px/1.5 system-ui;color:#183934;padding:12px}
table{width:100%;border-collapse:collapse}td,th{padding:9px;border-bottom:1px solid #ddd;text-align:left}
.yes{background:#e5f4ec}.no{background:#fff0e4}meter{width:55%;margin:0 12px}b{display:inline-block;width:80px}</style>
<h1>Сравнение поиска по документам</h1>
<p>Учебная выборка · 12 фрагментов · 24 вопроса с ответом и 6 без ответа. Оценивается поиск до генерации Qwen.</p>"""
    for j,(label,n) in enumerate([('Верный фрагмент на первом месте',24),('Верный фрагмент в тройке',24),('Пустая выдача при отсутствии ответа',6)]):
        html += f'<h3>{label}</h3>'
        for name,counts in zip(methods,stats):
            k = counts[j]
            html += f'<div><b>{name}</b><meter value="{k}" max="{n}"></meter>{k}/{n} · {k/n:.1%}</div>'
    html += '<h2>Порядок найденных фрагментов</h2><p>Зелёный фон — эталон в тройке или верная пустая выдача. Персиковый — промах.</p><table><tr><th>Вопрос</th><th>Эталон</th><th>BM25</th><th>E5</th><th>Гибрид</th></tr>'
    html += details + '</table><h2>Фрагменты</h2><ol>' + ''.join(f'<li>{t}</li>' for t,*_ in cases) + '</ol>'
    (Path(__file__).resolve().parents[1] / 'reports').mkdir(exist_ok=True)
    (Path(__file__).resolve().parents[1] / 'reports' / 'comparison.html').write_text(html, encoding='utf-8')
    print(dict(zip(methods,stats)))


if __name__ == '__main__':
    run()
