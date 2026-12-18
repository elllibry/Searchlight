import json
import re
import sqlite3
from pathlib import Path
import semantic
import rerank
import multirag
import claims
import dialogue
import local_ollama
import pdf_text
from flask import Flask, request, render_template, g, abort, redirect, url_for, Response, stream_with_context
import rag

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=151*1024*1024, DATABASE=Path(__file__).with_name('data.sqlite'),
                  TRUSTED_HOSTS=['localhost','127.0.0.1'])


def db():
    if 'db' not in g:
        g.db = sqlite3.connect(app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
        g.db.execute('CREATE TABLE IF NOT EXISTS chunks(name TEXT,page INTEGER,body TEXT,terms TEXT)')
        if 'e5' not in {r['name'] for r in g.db.execute('PRAGMA table_info(chunks)')}:
            g.db.execute('ALTER TABLE chunks ADD COLUMN e5 BLOB')
        g.db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS turns(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                question TEXT NOT NULL, answer TEXT, notice TEXT, mode TEXT, sources TEXT
            );
            CREATE INDEX IF NOT EXISTS chat_turns ON turns(chat_id,id);
        """)
        if 'context_query' not in {r['name'] for r in g.db.execute('PRAGMA table_info(turns)')}:
            g.db.execute('ALTER TABLE turns ADD COLUMN context_query TEXT')
        migrate_documents(g.db)
        if 'original_pdf' not in {r['name'] for r in g.db.execute('PRAGMA table_info(chunks)')}:
            g.db.execute('ALTER TABLE chunks ADD COLUMN original_pdf TEXT')
    return g.db


def migrate_documents(con):
    if any(r['name'] == 'chat_id' for r in con.execute('PRAGMA table_info(chunks)')):
        return
    with con:
        con.execute('BEGIN IMMEDIATE')
        if any(r['name'] == 'chat_id' for r in con.execute('PRAGMA table_info(chunks)')):
            return
        con.execute('ALTER TABLE chunks ADD COLUMN chat_id INTEGER REFERENCES chats(id) ON DELETE CASCADE')
        if con.execute('SELECT 1 FROM chunks LIMIT 1').fetchone():
            ids = con.execute('SELECT id FROM chats LIMIT 2').fetchall()
            owner = ids[0]['id'] if len(ids)==1 else con.execute(
                'INSERT INTO chats(title) VALUES (?)', ('Прежние документы',)).lastrowid
            con.execute('UPDATE chunks SET chat_id=?', (owner,))
        con.execute('CREATE INDEX chunks_chat ON chunks(chat_id,name)')


def upload_files(con, chat_id, files):
    errors = []
    added = 0
    for f in files:
        name = Path(f.filename or 'документ').name
        if f.stream.seek(0, 2) > 15*1024*1024:
            errors.append(f'{name} — больше 15 МБ')
            continue
        f.stream.seek(0)
        try:
            rows = [(p, body, ' '.join(rag.tokens(body)))
                    for p, text in rag.pages(f.stream, name) for body in rag.chunks(text)]
        except Exception:
            rows = []
        if not rows:
            errors.append(f'{name} — не удалось прочитать текст')
            continue
        with con:
            con.execute('BEGIN IMMEDIATE')
            if chat_id is None:
                chat_id = con.execute('INSERT INTO chats(title) VALUES (?)', (name[:60],)).lastrowid
            if con.execute('SELECT 1 FROM chunks WHERE chat_id=? AND name=? LIMIT 1',
                           (chat_id, name)).fetchone():
                errors.append(f'{name} — уже есть в этом чате')
                continue
            con.executemany('INSERT INTO chunks(chat_id,name,page,body,terms) VALUES (?,?,?,?,?)',
                            ((chat_id,name,*row) for row in rows))
            added += 1
    return chat_id, added, errors


def indexed_rows(con, chat_id):
    rows = con.execute('SELECT rowid,* FROM chunks WHERE chat_id=? ORDER BY rowid', (chat_id,)).fetchall()
    changes = []
    notes = {}
    for row in rows:
        if row['page'] is not None:
            key = row['name'],row['page']
            notes.setdefault(key,set()).update(re.findall(
                r'(?<!\w)(\d{1,2})([A-Z]{2,}) (?=\()', row['body']))
    for row in rows:
        if row['page'] is not None and row['original_pdf'] is None:
            body = pdf_text.clean(row['body'], row['page'])
            body = pdf_text.remove_notes(body, notes[row['name'],row['page']])
            if body != row['body']:
                changes.append((body, ' '.join(rag.tokens(body)), row['rowid'], chat_id, row['body']))
    if changes:
        with con:
            con.executemany('UPDATE chunks SET original_pdf=body,body=?,terms=?,e5=NULL WHERE rowid=? AND chat_id=? AND body=?',changes)
        rows = con.execute('SELECT rowid,* FROM chunks WHERE chat_id=? ORDER BY rowid',(chat_id,)).fetchall()
    return rows


@app.teardown_appcontext
def close_db(error):
    if 'db' in g:
        g.pop('db').close()


@app.errorhandler(413)
def too_large(error):
    return 'Слишком большой запрос. Выберите меньше файлов.', 413


@app.get('/_searchlight/ready')
def ready():
    return Response('Searchlight-local-v1', mimetype='text/plain',
                    headers={'Cache-Control': 'no-store'})


@app.route('/', methods=['GET', 'POST'])
@app.route('/chat/<int:chat_id>', methods=['GET', 'POST'])
def home(chat_id=None):
    con = db()
    chat = con.execute('SELECT * FROM chats WHERE id=?', (chat_id,)).fetchone()
    if chat_id is not None and not chat:
        abort(404)
    turns = [dict(t, hits=json.loads(t['sources'])) for t in con.execute(
        'SELECT * FROM turns WHERE chat_id=? ORDER BY id', (chat_id,))]
    # Исправляем переносы для просмотра, оригинальная история остаётся в базе.
    for turn in turns:
        if any(h['page'] for h in turn['hits']):
            if turn['answer'] and '- ' in turn['answer']:
                turn['answer'] = '\n'.join(pdf_text.clean(line) for line in turn['answer'].split('\n'))
            for hit in turn['hits']:
                if hit['page']:
                    hit['body'] = pdf_text.clean(hit['body'], hit['page'])
    default = turns[-1]['mode'] if turns else ('hybrid' if semantic.available() else 'bm25')
    notice = answer = question = ''
    hits = []
    models = rag.available_models()
    preferred = rag.DEFAULT_MODEL if rag.DEFAULT_MODEL in models else next(iter(models), None)
    size = request.form.get('size', preferred)
    if size == local_ollama.TAG and size not in models:
        size = preferred
        notice = 'Ollama недоступна. ' + (f'Выбрана Qwen 2.5 · {size}.' if size else 'Доступен только поиск.')
    if size is not None and size not in models:
        abort(400, 'Неизвестная модель')
    mode = request.form.get('mode', default)
    if mode not in ('hybrid', 'semantic', 'bm25'):
        abort(400)
    if request.method == 'POST':
        if request.headers.get('Origin') not in (None, request.host_url.rstrip('/')):
            abort(403)
        if 'delete_chat' in request.form:
            with con:
                con.execute('DELETE FROM chats WHERE id=?', (request.form.get('delete_chat',type=int),))
            return redirect(url_for('home', chat_id=chat_id if chat_id and chat_id != request.form.get('delete_chat',type=int) else None),303)
        if 'file' in request.files:
            chat_id, added, errors = upload_files(con, chat_id, request.files.getlist('file'))
            url = url_for('home', chat_id=chat_id)
            if request.headers.get('Accept') == 'application/json':
                return dict(url=url, added=added, errors=errors)
            return redirect(url,303)
        elif 'remove' in request.form:
            with con:
                con.execute('DELETE FROM chunks WHERE chat_id=? AND name=?',(chat_id,request.form['remove']))
            return redirect(url_for('home', chat_id=chat_id),303)
        else:
            question = request.form.get('question','').strip()[:500]
            if not question:
                abort(400)
            rows = indexed_rows(con, chat_id)
            if not rows:
                abort(400, 'Сначала добавьте документы в чат.')
            recalled = dialogue.recall(question, turns)
            try:
                query = question if recalled else dialogue.resolve(question, turns, rows, size)
            except Exception:
                app.logger.exception('Не удалось уточнить тему диалога')
                query = question
            check = mode == 'hybrid' and size and claims.is_claim(query)
            restyle = query != question and re.search(r'проще|подробнее|короче|простыми словами',question,re.I)
            history = dialogue.recent(turns,rows)[-1:] if restyle else []
            parts = []
            if not recalled and mode == 'hybrid' and size and not check and not restyle and multirag.complex_question(query):
                try:
                    if query != question and query.startswith('Сравни ') and '. ' in query and query.count('?')==2:
                        parts = [q.strip()+'?' for q in query.split('. ',1)[1].split('?') if q.strip()]
                    else:
                        parts = multirag.plan(query, size)
                    if len(parts) >= 2:
                        hits = multirag.retrieve(con, query, parts, rows)
                except Exception:
                    app.logger.exception('Ошибка составного поиска')
                if not hits:
                    parts = []
            if not recalled and not parts:
                if mode != 'bm25':
                    try:
                        hits = (rerank.hybrid(con, query, rows) if mode == 'hybrid'
                                else semantic.search(con, query, rows))
                    except Exception:
                        app.logger.exception('Ошибка E5')
                        mode = 'bm25'
                        notice = 'E5 недоступна. Выполнен поиск BM25. '
                if mode == 'hybrid':
                    hits = rag.expand(query, hits, rows)
                if mode == 'bm25':
                    hits = rag.search(query, rows)
            direct = None if parts or check else (rag.numbered_list(query, hits, rows) or rag.matching_list(query, hits, rows))
            if direct:
                answer, source = direct
                hits = [source]
            streaming = request.headers.get('Accept') == 'application/x-ndjson'

            def reply():
                nonlocal answer, notice
                if recalled:
                    answer = recalled
                    yield json.dumps({'text':answer}) + '\n'
                elif not hits:
                    notice += 'Совпадений нет. Попробуйте другие ключевые слова.'
                elif direct:
                    for line in answer.splitlines(keepends=True):
                        yield json.dumps({'text': line}) + '\n'
                elif size is not None:
                    try:
                        if check:
                            answer = claims.verify(query, hits, size)
                            yield json.dumps({'text':answer}) + '\n'
                        elif parts:
                            yield json.dumps({'parts':parts}) + '\n'
                            for text in multirag.compose(query,parts,hits,size):
                                answer += text
                                yield json.dumps({'text':text}) + '\n'
                        elif streaming:
                            for text in rag.generate_stream(query, hits, history, size):
                                answer += text
                                yield json.dumps({'text': text}) + '\n'
                        else:
                            answer = rag.generate(query, hits, history, size)
                        if not answer.strip():
                            notice += 'Модель вернула пустой ответ.'
                    except Exception:
                        answer = ''
                        app.logger.exception('Ошибка модели')
                        notice = 'Не удалось сформировать ответ. Ниже найденные фрагменты.'
                else:
                    notice = 'Модель ещё не установлена. Доступен поиск по тексту.'
                if (not parts and answer and any(h['page'] for h in hits)
                        and not re.search('нет данных|недостаточно данных',answer,re.I)):
                    links = multirag.citations(answer,hits)
                    if links:
                        answer += ' ' + links
                        yield json.dumps({'text':' '+links}) + '\n'
                sources = [{k: h[k] for k in ('name','page','body','methods','similarity') if k in h.keys()}
                           for h in hits]
                with db() as con:
                    if not turns:
                        title = ' '.join(question.split())
                        con.execute('UPDATE chats SET title=? WHERE id=?',
                                    (title[:60] + ('…' if len(title)>60 else ''), chat_id))
                    con.execute('INSERT INTO turns(chat_id,question,answer,notice,mode,sources,context_query) VALUES (?,?,?,?,?,?,?)',
                                (chat_id, question, answer, notice, mode, json.dumps(sources, ensure_ascii=False), query if query != question else None))
                yield '{"done":true}\n'

            if streaming:
                return Response(stream_with_context(reply()), mimetype='application/x-ndjson',
                                headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})
            list(reply())
            return redirect(url_for('home',chat_id=chat_id),303)
    docs = con.execute('SELECT name,count(*) AS total FROM chunks WHERE chat_id=? GROUP BY name',(chat_id,)).fetchall()
    chats = con.execute("""SELECT c.id,c.title FROM chats c LEFT JOIN turns t ON c.id=t.chat_id
                           GROUP BY c.id ORDER BY max(t.id) IS NULL DESC, max(t.id) DESC, c.id DESC""").fetchall()
    return render_template('index.html', docs=docs, notice=notice, chat=chat, chats=chats,
                           turns=turns, mode=mode, models=models, size=size)


if __name__ == '__main__':
    app.run(port=5055)
