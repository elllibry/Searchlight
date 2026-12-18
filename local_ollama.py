"""Локальный Ollama, без загрузки весов и без HTTP-прокси."""
from http.client import HTTPConnection, HTTPException
import json

TAG = 'qwen3.5:2b'


def available():
    conn = HTTPConnection('127.0.0.1', 11434, timeout=0.5)
    try:
        conn.request('GET', '/api/tags')
        response = conn.getresponse()
        return response.status == 200 and any(
            item.get('name') == TAG for item in json.load(response)['models'])
    except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError):
        return False
    finally:
        conn.close()


class LocalModel:
    def close(self):
        # Ollama управляет памятью самостоятельно, сервер используется и другими проектами.
        pass

    def create_chat_completion(self, messages, temperature, max_tokens, stream=False):
        pieces = self._stream(messages, temperature, max_tokens)
        if stream:
            return pieces
        text = ''.join(p['choices'][0]['delta']['content'] for p in pieces)
        return {'choices': [{'message': {'content': text}}]}

    def _stream(self, messages, temperature, max_tokens):
        payload = dict(model=TAG, messages=messages, stream=True, think=False,
                       options=dict(temperature=temperature, num_ctx=8192, num_predict=max_tokens))
        conn = HTTPConnection('127.0.0.1', 11434, timeout=120)
        try:
            conn.request('POST', '/api/chat', json.dumps(payload).encode(),
                         {'Content-Type': 'application/json'})
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f'Ollama HTTP {response.status}')
            for line in response:
                if not line.strip():
                    continue
                event = json.loads(line)
                if event.get('error'):
                    raise RuntimeError(event['error'])
                text = event.get('message', {}).get('content')
                if text:
                    yield {'choices': [{'delta': {'content': text}}]}
                if event.get('done'):
                    return
            raise RuntimeError('Ollama прервала ответ')
        finally:
            conn.close()
