import io
import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path
from docx import Document
from app import app
import rag


class Tests(unittest.TestCase):
    def test_search(self):
        rows = [dict(terms=' '.join(rag.tokens(t))) for t in ['Копия файла','Режим работы']]
        self.assertEqual(rag.search('копии',rows),rows[:1])
        self.assertFalse(rag.search('билет',rows))

    def test_docx(self):
        stream = io.BytesIO()
        d = Document()
        d.add_paragraph('Тест')
        d.save(stream)
        self.assertEqual(list(rag.pages(stream,'a.docx')),[(None,'Тест')])

    def test_upload(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(app.config, DATABASE=tmp+'/test.sqlite'), patch.object(rag,'available_models',return_value={}):
            c = app.test_client()
            url = c.post('/',data={'file':(io.BytesIO(Path('examples/Пример.txt').read_bytes()),'a.txt')}).location
            self.assertIn('14 дней',c.post(url,follow_redirects=True,data={'question':'копии'}).get_data(as_text=True))
            page = c.post(url,follow_redirects=True,data={'remove':'a.txt'}).get_data(as_text=True)
            self.assertNotIn('name="remove" value="a.txt"',page)
            self.assertIn('[1] a.txt',page)
            self.assertEqual(c.post(url,data={'question':'копии'}).status_code,400)

    @unittest.skipUnless(Path('models/e5.onnx').exists(), 'Нужна модель E5')
    def test_semantic(self):
        import sqlite3
        import semantic
        with tempfile.TemporaryDirectory() as tmp, patch.dict(app.config, DATABASE=tmp+'/test.sqlite'), patch('rag.generate',return_value='OK'), patch('multirag.complete',return_value='NEW'):
            with sqlite3.connect(app.config['DATABASE']) as con:
                con.execute('CREATE TABLE chunks(name TEXT,page INTEGER,body TEXT,terms TEXT)')
                for text in [Path('examples/Пример.txt').read_text(), 'Обед в столовой начинается в полдень.',
                             'Сотрудникам предоставляется отпуск на 28 календарных дней.']:
                    con.execute('INSERT INTO chunks VALUES (?,NULL,?,?)',('doc',text,' '.join(rag.tokens(text))))
            c = app.test_client()
            def ask(mode, question='Как долго доступны бэкапы?'):
                return c.post('/chat/1',follow_redirects=True,data=dict(question=question,mode=mode)).get_data(as_text=True)
            self.assertIn('Совпадений нет',ask('bm25'))
            self.assertIn('[1] doc',ask('semantic'))
            with patch('semantic.embed', wraps=semantic.embed) as encode:
                self.assertIn('14 дней',ask('semantic'))
                self.assertEqual(encode.call_count,1)
            self.assertIn('Совпадений нет',ask('semantic','Какая столица Бразилии?'))

    def test_fusion(self):
        a,b,c,d = [dict(rowid=i) for i in range(4)]
        hits = rag.fuse([a,b,c], [d,b])
        self.assertEqual([x['rowid'] for x in hits], [1,0,3])
        self.assertEqual(hits[0]['methods'], ['BM25','E5'])
        self.assertEqual(rag.fuse([],[]), [])
        self.assertEqual(rag.fuse([], [a])[0]['methods'], ['E5'])

    @patch('rag.available_models', return_value={'7B': rag.LARGE_MODEL})
    def test_chats(self, _models):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(app.config, DATABASE=tmp+'/test.sqlite'), patch('rag.generate',return_value='Ответ') as gen:
            c = app.test_client()
            def upload():
                return c.post('/',data={'file':(io.BytesIO('Копии доступны ежедневно'.encode()),'a.txt')}).location
            def ask(url,q):
                return c.post(url,data=dict(question=q,mode='bm25')).location
            first = ask(upload(), 'Копии доступны?')
            second = ask(upload(), 'Ежедневно?')
            self.assertNotEqual(first,second)
            with patch('multirag.complete',return_value='Копии доступны ежедневно?') as rewrite:
                self.assertEqual(ask(first,'А они доступны?'),first)
                self.assertIn('Копии доступны?',rewrite.call_args.args[1])
                self.assertNotIn('Ежедневно?',rewrite.call_args.args[1])
            self.assertEqual(gen.call_args.args[0],'Копии доступны ежедневно?')
            self.assertIn('С учётом переписки',c.get(first).get_data(as_text=True))
            c.post(first,data={'remove':'a.txt'})
            page = c.get(first).get_data(as_text=True)
            self.assertEqual(page.count('class="turn"'),2)
            self.assertIn('Копии доступны ежедневно',page)
            self.assertEqual(c.get(second).get_data(as_text=True).count('class="turn"'),1)
            self.assertEqual(c.get('/').get_data(as_text=True).count('class="turn"'),0)
            c.post(first,data={'delete_chat':first.split('/')[-1]})
            self.assertEqual(c.get(first).status_code,404)
            self.assertEqual(c.get(second).status_code,200)

    def test_batch_isolation(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp, patch.dict(app.config, DATABASE=tmp+'/test.sqlite'), patch('rag.generate',return_value='OK'):
            c = app.test_client()
            def upload(url, files):
                return c.post(url, headers={'Accept':'application/json'},
                              data={'file':[(io.BytesIO(text.encode()),name) for name,text in files]}).get_json()
            batch = upload('/', [('a.txt','Бюджет 100'),('b.txt','Срок март'),('bad.txt',''),('a.txt','Бюджет 300')])
            self.assertEqual((batch['added'],len(batch['errors'])),(2,2))
            a = batch['url']
            b = upload('/', [('a.txt','Бюджет 200')])['url']
            self.assertNotEqual(a,b)
            self.assertNotIn('b.txt',c.get(b).get_data(as_text=True))
            self.assertNotIn('Документы чата <span>2',c.get('/').get_data(as_text=True))
            for mode in ('bm25','semantic','hybrid'):
                page=c.post(b,data=dict(mode=mode,question='Бюджет'),follow_redirects=True).get_data(as_text=True)
                self.assertIn('Бюджет 200',page)
                self.assertNotIn('Бюджет 100',page)
            c.post(a,data={'remove':'a.txt'})
            self.assertIn('a.txt',c.get(b).get_data(as_text=True))
            c.post(a,data={'delete_chat':a.split('/')[-1]})
            with sqlite3.connect(app.config['DATABASE']) as con:
                self.assertEqual(con.execute('SELECT body FROM chunks').fetchall(), [('Бюджет 200',)])
            self.assertEqual(upload('/',[('empty.txt','')])['url'],'/')

    def test_stream(self):
        import json
        import sqlite3
        finished = []
        def pieces(*args):
            yield '14 '
            yield 'дней.'
            finished.append(True)

        with tempfile.TemporaryDirectory() as tmp, patch.dict(app.config, DATABASE=tmp+'/test.sqlite'), patch('rag.generate_stream', pieces), patch.object(rag,'MODEL',Path(__file__)):
            c = app.test_client()
            url = c.post('/',data={'file':(io.BytesIO('Копии 14 дней'.encode()),'a.txt')}).location
            response = c.post(url,data=dict(question='Копии?',mode='bm25'),
                              headers={'Accept':'application/x-ndjson'},buffered=False)
            events = iter(response.response)
            self.assertEqual(json.loads(next(events)), {'text':'14 '})
            self.assertFalse(finished)
            self.assertEqual([json.loads(e) for e in events], [{'text':'дней.'},{'done':True}])
            with sqlite3.connect(app.config['DATABASE']) as con:
                self.assertEqual(con.execute('SELECT answer FROM turns').fetchall(), [('14 дней.',)])
            self.assertIn('[1] a.txt',c.get(url).get_data(as_text=True))

    def test_exact_code(self):
        import rerank
        rows=[dict(rowid=i,body=f'Ошибка E{code}') for i,code in enumerate([401,403])]
        self.assertEqual(rerank.hybrid(None,'Ошибка E999?',rows),[])
        with patch('semantic.search',return_value=[]) as search, patch('rag.search',return_value=[]):
            rerank.hybrid(None,'Что означает e403?',rows)
            self.assertEqual(search.call_args.args[2],[rows[1]])

    def test_strip_prompt(self):
        chunks = ['Докумен','ты: текст','\nВопрос: тест','\nКраткий ответ: Да']
        prompt = 'Документы: текст\nВопрос: тест\nКраткий ответ:'
        self.assertEqual(''.join(rag.clean_stream(chunks,prompt)), 'Да')
        self.assertEqual(''.join(rag.clean_stream(['Документ','ы нужны'],prompt)), 'Документы нужны')

    def test_pdf_breaks(self):
        import pdf_text
        text = '6 1. Свойства микр о- контроллеров при необх о- димости изменения пр о- граммы.'
        self.assertEqual(pdf_text.clean(text,6),'1. Свойства микроконтроллеров при необходимости изменения программы.')
        self.assertEqual(pdf_text.clean('Cortex-M3, 32-битный, аналого-цифровой'), 'Cortex-M3, 32-битный, аналого-цифровой')
        self.assertEqual(pdf_text.clean('пре-\nобразования'), 'преобразования')

    def test_page_continuation(self):
        first = dict(name='a.pdf',page=6,rowid=1,body='Архитектурные особенности STM32F100.')
        other = dict(name='b.pdf',page=6,rowid=2,body='Другой файл')
        second = dict(first,rowid=3,body=first['body']+' Частота 24 МГц.')
        toc = dict(first,rowid=4,body='Оглавление ...')
        hits = rag.expand('Опиши архитектурные особенности', [first,toc], [first,other,second,toc])
        self.assertEqual([x['body'] for x in hits],[first['body'],'Частота 24 МГц.'])

    def test_pdf_notes(self):
        import pdf_text
        text = 'STM32F100 (IWDG1и WWDG2) CEC HDMI3'
        self.assertEqual(pdf_text.remove_notes(text,[('1','IWDG'),('2','WWDG'),('3','CEC')]),
                         'STM32F100 (IWDG и WWDG) CEC HDMI')

    def test_exact_list(self):
        body = ('Введение. Регистры, обеспечивающие работу TIM1: • TIM1_CR1– управление; '
                '• TIM1_PSC – предделитель; • TIM1_CCMR2 – режим захвата/сравнения; '
                '• TIM1_CCER – разрешение захвата/сравнения. Таймеры TIM2÷4 используют TIMx_CNT.')
        q = 'какие регистры обеспечивают работу tim1'
        result, hit = rag.matching_list(q,[dict(body=body)])
        self.assertEqual(result.count('•'),4)
        self.assertNotIn('TIM2',hit['body'])
        self.assertIsNone(rag.matching_list(q,[dict(body=body.replace('TIM1','TIM10'))]))
        self.assertIsNone(rag.matching_list(q,[dict(body=body.split('TIM1_CCER')[0])]))
        self.assertIsNone(rag.matching_list(q,[dict(body=body),dict(body=body.replace('CR1','CR2'))]))

    def test_select_model(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(app.config, DATABASE=tmp+'/test.sqlite'), \
                patch('rag.available_models',return_value={'1.5B':Path('small'),'7B':Path('large')}), \
                patch('rag.generate_stream',return_value=['14 дней']) as generate:
            client=app.test_client()
            url=client.post('/',data={'file':(io.BytesIO('Копии 14 дней'.encode()),'a.txt')}).location
            for size in ['7B','1.5B']:
                response=client.post(url,data=dict(question='Копии?',mode='bm25',size=size),
                                     headers={'Accept':'application/x-ndjson'})
                self.assertIn('"done":true',response.get_data(as_text=True))
                self.assertEqual(generate.call_args.args[-1],size)
            self.assertEqual(client.post(url,data={'size':'other','question':'Копии?'}).status_code,400)

    def test_model_released(self):
        paths={'1.5B':Path('small'),'7B':Path('large')}
        with patch.object(rag,'_active_model',None), patch.object(rag,'_active_path',None), \
                patch('rag.available_models',return_value=paths), patch('llama_cpp.Llama') as loader:
            small=rag.model('1.5B')
            self.assertIs(small,rag.model('1.5B'))
            small.close.assert_not_called()
            rag.model('7B')
            small.close.assert_called_once()
            self.assertEqual(loader.call_count,2)

    def test_multi_selection(self):
        import multirag
        rows=[dict(rowid=i,body=f'Фрагмент {i}') for i in range(10)]
        groups=[rows[0:3],rows[3:6],rows[6:9],rows[0:3]]
        with patch('multirag.candidates',side_effect=groups):
            found=multirag.retrieve(None,'Запрос',['a','b','c'],rows)
        self.assertEqual([x['rowid'] for x in found[:3]],[0,3,6])
        self.assertEqual(len(found),8)
        self.assertEqual(len(set(x['body'] for x in found)),len(found))

    def test_multipart_missing(self):
        import multirag
        hits=[dict(page=14,body='Частота HSE',terms='частот hse')]
        parts=['Что такое HSE?', 'Какова цена?']
        with patch('multirag.complete',side_effect=['1. Частота HSE [99].','Нет данных']) as call:
            answer=''.join(multirag.compose('Вопрос',parts,hits,'7B'))
            self.assertEqual(call.call_count,2)
            self.assertIn('[1 · стр. 14]',answer)
            self.assertNotIn('[99]',answer)
            self.assertIn('Какова цена?',answer)

    def test_multipart_route(self):
        import json
        with tempfile.TemporaryDirectory() as tmp, patch.dict(app.config,DATABASE=tmp+'/test.sqlite'), \
                patch('rag.available_models',return_value={'7B':Path('test')}), \
                patch('multirag.complete',side_effect=['Какой срок?\nКакой размер?', '1. Срок 14 дней [1].\n2. Размер 15 МБ [2].']), \
                patch('multirag.retrieve',return_value=[
                    dict(name='a.pdf',page=p,body=t,terms=' '.join(rag.tokens(t)),methods=['BM25'])
                    for p,t in [(2,'Срок 14 дней'),(7,'Размер 15 МБ')]]):
            client=app.test_client()
            url=client.post('/',data={'file':(io.BytesIO(b'example'),'sample.txt')}).location
            response=client.post(url,data=dict(question='Какой срок? Какой размер?',mode='hybrid',size='7B'),
                                 headers={'Accept':'application/x-ndjson'})
            events=[json.loads(line) for line in response.data.splitlines()]
            self.assertEqual(len(events[0]['parts']),2)
            self.assertTrue(events[-1]['done'])
            page=client.get(url).get_data(as_text=True)
            self.assertIn('[1 · стр. 2]',page)
            self.assertIn('[2 · стр. 7]',page)

    def test_check_only_cited_sources(self):
        import multirag
        hits = [dict(body='GPIOx_ODR, 1,25 В'), dict(body='GPIOx_IDR 17 В')]
        self.assertTrue(multirag.supported('GPIOx_ODR 1.25 В', hits, '[1 · стр. 17]'))
        self.assertFalse(multirag.supported('GPIOx_ODR 17 В', hits, '[1 · стр. 17]'))
        self.assertFalse(multirag.supported('GPIOx_IDR', hits, '[1]'))

    def test_review_blocks_invented_values(self):
        import multirag
        hits = [dict(page=3, body='Срок 14 дней', terms='срок 14 ден')]
        with patch('multirag.complete', side_effect=['1. Срок 114 дней [1].\n2. Нет данных', 'Нет данных']):
            answer = ''.join(multirag.compose('Срок и цена?', ['Срок?', 'Цена?'], hits, '7B'))
        self.assertNotIn('114', answer)
        self.assertIn('не удалось подтвердить', answer)
        self.assertIn('нет данных', answer)

    def test_quantity_in_context(self):
        import multirag
        source = 'На один блок памяти выделяется 8 байтов, разделённых на 2 поля.'
        hits = [dict(body=source, page=8, terms=' '.join(rag.tokens(source)))]
        with patch('multirag.complete', return_value='1. 2 байта [1].'):
            answer = ''.join(multirag.compose('Размер блока?', ['Сколько байтов памяти в блоке?'], hits, '7B'))
        self.assertIn(source, answer)
        self.assertIn('[1 · стр. 8]', answer)

    def test_term_definition_includes_condition(self):
        import multirag
        source = 'Параметр RATE определяет скорость передачи. При этом учитывается задержка.'
        self.assertEqual(multirag.direct_evidence('Что задаёт RATE?', 'Скорость.', [dict(body=source)]), (source, 1))

    def test_device_number_is_not_a_measurement(self):
        import multirag
        hits = [dict(body='Срок службы 12 лет.')]
        self.assertTrue(multirag.supported('X300 служит 12 лет', hits, '[1]', 'Срок службы X300?'))
        self.assertFalse(multirag.supported('X300 служит 300 лет', hits, '[1]', 'Срок службы X300?'))

    def test_duplicate_response_numbering(self):
        import multirag
        source = 'Изделие весит 2 кг. Ширина 3 см.'
        hits = [dict(body=source, page=1, terms=' '.join(rag.tokens(source)))]
        with patch('multirag.complete', return_value='1. Вес 2 кг [1].\n2. Вес 2 кг [1].\n3. Ширина 3 см [1].'):
            answer = ''.join(multirag.compose('Габариты', ['Масса?', 'Вес?', 'Размер?'], hits, '7B'))
        self.assertEqual(answer.count('Вес 2 кг'), 1)
        self.assertIn('2. Ширина 3 см', answer)

    def test_keep_separate_identifier_roles(self):
        import multirag
        source = '1. Настроить порт в регистрах DEV_LOW и DEV_HIGH. 2. Защитить порт через DEV_LOCK.'
        self.assertEqual(multirag.direct_evidence('Какие регистры защищают порт?',
                         'DEV_LOW, DEV_HIGH, DEV_LOCK.', [dict(body=source)]), (source, 1))

    def test_numbered_list_continuation(self):
        start = 'Основные свойства материала: 1) прочность; 2) устойчивость к высоким'
        rows = [dict(name='a', page=8, rowid=1, body=start),
                dict(name='a', page=8, rowid=2, body=start[-25:]+' температурам; 3) гибкость. Следующая глава.')]
        question = 'свойства материала'
        answer, hit = rag.numbered_list(question, rows[:1], rows)
        self.assertIn('2. устойчивость к высоким температурам',answer)
        self.assertEqual(len(answer.split('\n\n')),4)
        self.assertNotIn('глава',answer)
        self.assertEqual(hit['page'],8)
        for override in [dict(name='b'),dict(page=9),dict(body=rows[1]['body'].replace('3)','4)'))]:
            self.assertIsNone(rag.numbered_list(question,rows[:1],[rows[0],dict(rows[1],**override)]))
        self.assertIsNone(rag.numbered_list('стоимость материала',rows[:1],rows))

    def test_ollama_stream(self):
        import local_ollama
        import json
        with patch('local_ollama.HTTPConnection') as connect:
            conn = connect.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.__iter__.side_effect = lambda: iter([
                b'{"message":{"thinking":"internal"}}',
                b'{"message":{"content":"OK"}}', b'{"done":true}'])
            model = local_ollama.LocalModel()
            result = model.create_chat_completion([], 0, 100)
            self.assertEqual(result['choices'][0]['message']['content'], 'OK')
            payload = json.loads(conn.request.call_args.args[2])
            self.assertFalse(payload['think'])
            self.assertEqual(payload['options']['num_ctx'],8192)
            conn.close.assert_called_once()

    def test_ollama_unavailable(self):
        with patch('local_ollama.HTTPConnection',side_effect=None) as conn:
            conn.return_value.request.side_effect = ConnectionRefusedError()
            self.assertNotIn('qwen3.5:2b', rag.available_models())

    def test_small_model_plan(self):
        import multirag
        with patch('multirag.complete') as model:
            parts = multirag.plan('Сравни ABC и XYZ по частоте. Какое напряжение?', 'qwen3.5:2b')
            self.assertEqual(parts,['ABC по частоте.', 'XYZ по частоте.', 'Какое напряжение?'])
            model.assert_not_called()

    def test_event_question_is_not_split(self):
        import multirag
        for start in ('Когда и кто', 'Кто и когда', 'Кто и в каком году'):
            self.assertFalse(multirag.complex_question(start+' впервые предложил эту модель развития общества?'))
        self.assertTrue(multirag.complex_question('Кто и когда открыл закон? Почему он важен?'))

    def test_reject_invented_query_names_and_dates(self):
        import multirag
        with patch('multirag.complete',return_value='Когда выступил Иван Петров?\nЧто произошло в 1998 году?\nКто выступил на собрании?\nГде прошло собрание?'):
            self.assertEqual(multirag.plan('Кто выступил на собрании и где оно прошло?', '7B'),
                             ['Кто выступил на собрании?', 'Где прошло собрание?'])

    def test_bullets_across_chunks(self):
        start = 'Условия заявки: • заполнить анкету; • приложить копию'
        rows = [dict(rowid=1, name='a', page=1, body=start),
                dict(rowid=2, name='a', page=1, body=start[-25:]+' паспорта; • отправить заявку.')]
        question = 'Условия заявки'
        result, hit = rag.matching_list(question, rows[:1], rows)
        self.assertEqual(result.count('•'), 3)
        self.assertIn('копию паспорта', hit['body'])
        rows[1]['name']='other'
        self.assertIsNone(rag.matching_list(question, rows[:1], rows))

    def test_distinct_pages_preserve_values(self):
        import rerank
        hits = [dict(page=n, name='a',body=t) for n,t in enumerate(
            ['Введение .......... 10','Предел −2 В','1 Предел −2 В','Предел +2 В'])]
        self.assertEqual(rerank.clean_ranked(hits),[hits[1],hits[3]])
        self.assertEqual(rerank.clean_ranked(hits[:1]),hits[:1])

    def test_repeated_facts_preserve_exceptions(self):
        import multirag
        previous = [('При сбое линии возникает сигнал ABC', '[1]')]
        self.assertTrue(multirag.repeated_fact('При сбое линии сигнал ABC','[1]',previous))
        self.assertFalse(multirag.repeated_fact('При сбое линии сигнал ABC','[2]',previous))
        self.assertFalse(multirag.repeated_fact('При сбое линии не возникает сигнал ABC','[1]',previous))
        self.assertFalse(multirag.repeated_fact('Вход 2, выход 1','[1]',[('Вход 1, выход 2','[1]')]))

    def test_definition_after_refusal(self):
        import multirag
        source = 'Поле RATE определяет скорость передачи данных.'
        hits=[dict(body=source,page=9,terms=' '.join(rag.tokens(source)))]
        with patch('multirag.complete',side_effect=['1. Нет данных','Нет данных']):
            answer=''.join(multirag.compose('Что задаёт RATE?', ['Что задаёт RATE?'],hits,'7B'))
        self.assertIn(source,answer)
        self.assertIn('[1 · стр. 9]',answer)

    def test_port_register_role(self):
        import multirag
        hits = [dict(body='Порт DEV1.'), dict(body='Регистры ввода – DEV_IN и вывода – DEV_OUT.')]
        self.assertEqual(multirag.register_evidence('Какой регистр вывода порта?',hits),
                         (hits[1]['body'],2))
        hits.append(dict(body='Регистр вывода – OTHER_OUT.'))
        self.assertIsNone(multirag.register_evidence('Какой регистр вывода порта?', hits))
        self.assertIsNone(multirag.register_evidence('Какой порт?', hits))

    def test_detect_claim_without_splitting(self):
        import claims
        for text in ['Правда ли, что флаг синий?', 'Вход активен. Это так?',
                     'Мотор работает, верно?', 'Это соответствует учебнику?',
                     'Достаточно ли ровно двух секунд?']:
            self.assertTrue(claims.is_claim(text))
        self.assertFalse(claims.is_claim('Как подключить мотор? Какой порт нужен?'))
        self.assertFalse(claims.is_claim('Что означает обозначение ABC?'))

    def test_boundary_comparison(self):
        import claims
        q = 'Достаточно ли для запуска насоса давления ровно 5 бар?'
        s = 'Для запуска насоса давление должно быть больше 5 бар.'
        self.assertEqual(claims.strict_boundary(q,s),s)
        for other in (s.replace('5','4'), s.replace('бар','МПа'), s.replace('больше','не меньше')):
            self.assertIsNone(claims.strict_boundary(q,other))

    def test_claim_retry_and_evidence(self):
        import claims
        body = 'Время запуска двигателя 6 секунд.'
        hits = [dict(body=body,terms=' '.join(rag.tokens(body)),page=2)]
        with patch('multirag.complete',side_effect=['Да. Время запуска двигателя 66 секунд.', 'Нет. '+body]):
            self.assertEqual(claims.verify('Верно ли, что запуск длится 66 секунд?',hits,'7B'), 'Нет. '+body)
        with patch('multirag.complete',return_value='Недостаточно данных'):
            self.assertEqual(claims.verify('Верно ли, что автор родился в мае?',hits,'7B'), 'Недостаточно данных')

    def test_relative_clause_is_not_a_question(self):
        import multirag
        with patch('multirag.complete',return_value='Как называлась книга?\nиз которой взяли цитату\nКто написал книгу?'):
            self.assertEqual(multirag.plan('Как называлась книга, из которой взяли цитату, и кто написал книгу?', '7B'),
                             ['Как называлась книга, из которой взяли цитату', 'кто написал книгу?'])

    def test_tabular_claim_uses_row_not_neighbour(self):
        import claims
        hits = [dict(body='№ контакта основная функция режим XYZ 12 AA2 TX 13 AA3 RX 14 AA4')]
        self.assertEqual(claims.table_fact('У контакта 12 основная функция AA3. Это так?',hits),
                         'Нет. Основная функция контакта 12 — AA2.')
        self.assertEqual(claims.table_fact('У контакта 12 основная функция AA2. Это так?',hits),
                         'Да. Основная функция контакта 12 — AA2.')
        self.assertIsNone(claims.table_fact('У контакта 22 основная функция AA2. Это так?',hits))

    def test_recover_excerpt_after_refusal(self):
        import claims
        body = 'Первый официальный выпуск нового журнала датирован 1971 годом.'
        hits=[dict(body=body,terms=' '.join(rag.tokens(body)),page=1)]
        with patch('multirag.complete',side_effect=['Недостаточно данных','Нет. Первый выпуск датирован 1971 годом.']) as model:
            result = claims.verify('Верно ли, что первый официальный выпуск нового журнала вышел в 2000 году?', hits,'7B')
            self.assertIn('1971',result)
            self.assertIn('Выдержка',model.call_args.args[1])

    def test_followup_chain(self):
        import dialogue
        turns=[]
        for original,expected in [('Что такое HSI?', 'Что такое HSI?'),
                                  ('А какая у него частота?', 'Какая у HSI частота?'),
                                  ('А у HSE?', 'Какая у HSE частота?'),
                                  ('Сравни их','Сравни HSI и HSE. Какая у HSI частота? Какая у HSE частота?'),
                                  ('Что такое DMA?', 'Что такое DMA?'),
                                  ('Сколько у него каналов?', 'Сколько у DMA каналов?')]:
            result=dialogue.resolve(original,turns,[], '7B')
            self.assertEqual(result, expected)
            turns.append(dict(question=original,context_query=result,answer='Ответ',hits=[]))

    def test_context_limit_and_validation(self):
        import dialogue
        turns=[dict(question=f'Тема {i}', answer='пример [3 · стр. 123]',hits=[]) for i in range(10)]
        with patch('multirag.complete',return_value='Почему это важно для XYZ999?') as complete:
            self.assertEqual(dialogue.resolve('Почему?',turns,[], '7B'),'Почему?')
            prompt=complete.call_args.args[1]
            self.assertNotIn('Тема 3',prompt)
            self.assertIn('Тема 4',prompt)
            self.assertNotIn('стр. 123',prompt)
        turns[-1]['hits']=[dict(name='удалённый.pdf')]
        self.assertEqual(dialogue.recent(turns,[dict(name='другой.pdf')]),[])

    def test_context_ordinal_and_recall(self):
        import dialogue
        turns=[dict(question='Список',answer='1. Альфа\n2. Бета [2 · стр. 12]',hits=[])]
        self.assertEqual(dialogue.resolve('А второй?',turns,[], '7B'),'Объясни подробнее этот пункт по документам: Бета')
        self.assertIn('Список',dialogue.recall('Что я спрашивал в начале?',turns))
        self.assertIsNone(dialogue.recall('Что такое список?',turns))

    def test_context_persists_after_page_load(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp, patch.dict(app.config,DATABASE=tmp+'/test.sqlite'), \
                patch('rag.available_models', return_value={'7B':Path('test')}), patch('rag.generate',return_value='8 МГц'):
            client=app.test_client()
            url=client.post('/',data={'file':(io.BytesIO('Частота HSI 8 МГц'.encode()),'a.txt')}).location
            for q in ['Что такое HSI?', 'А какая у него частота?', 'Что я спрашивал до этого?']:
                client.post(url,data=dict(question=q,mode='bm25'))
                client=app.test_client()
            with sqlite3.connect(app.config['DATABASE']) as con:
                rows=con.execute('SELECT question,context_query,answer FROM turns ORDER BY id').fetchall()
            self.assertEqual(rows[1][:2],('А какая у него частота?','Какая у HSI частота?'))
            self.assertIn(rows[1][0],rows[2][2])
            self.assertIn('С учётом переписки',client.get(url).get_data(as_text=True))

    def test_desktop_ready(self):
        with patch('rag.model') as model:
            response = app.test_client().get('/_searchlight/ready')
            self.assertEqual(response.data,b'Searchlight-local-v1')
            self.assertEqual(response.headers['Cache-Control'],'no-store')
            model.assert_not_called()
