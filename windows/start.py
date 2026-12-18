"""Portable Windows entry point, copied to desktop.py by build.py."""
import ctypes
import hashlib
import http.client
import os
from pathlib import Path
import sys
import tempfile
import threading
import urllib.request

ROOT = Path(__file__).resolve().parent
if not (ROOT / 'app.py').exists():
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))
HOST, PORT = '127.0.0.1', 5055
URL = f'http://{HOST}:{PORT}/'
E5 = 'Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78/'
RANK = 'cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/resolve/1427fd652930e4ba29e8149678df786c240d8825/'
FILES = {
    'tokenizer.json': (E5+'tokenizer.json', '0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39'),
    'e5.onnx': (E5+'onnx/model_quantized.onnx', 'f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193'),
    'rank.json': (RANK+'tokenizer.json', '62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626'),
    'rank.onnx': (RANK+'onnx/model_quint8_avx2.onnx', '6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b'),
    'qwen7.gguf': ('bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/8911e8a47f92bac19d6f5c64a2e2095bd2f7d031/Qwen2.5-7B-Instruct-Q4_K_M.gguf',
                   '65b8fcd92af6b4fefa935c625d1ac27ea29dcb6ee14589c55a8f115ceaaa1423'),
}


def message(text, flags=0x40):
    return ctypes.windll.user32.MessageBoxW(None, text, 'Searchlight', flags)


def download(path, source, expected):
    partial = path.with_suffix(path.suffix + '.part')
    digest = hashlib.sha256()
    offset = partial.stat().st_size if partial.exists() else 0
    request = urllib.request.Request('https://huggingface.co/' + source)
    if offset:
        request.add_header('Range', f'bytes={offset}-')
    try:
        response = urllib.request.urlopen(request, timeout=90)
    except urllib.error.HTTPError as error:
        if error.code == 416 and offset:
            partial.unlink()
            return download(path, source, expected)
        raise
    with response:
        resume = offset and response.status == 206
        if resume:
            with partial.open('rb') as previous:
                digest = hashlib.file_digest(previous, 'sha256')
        with partial.open('ab' if resume else 'wb') as out:
            while chunk := response.read(1024 * 1024):
                digest.update(chunk)
                out.write(chunk)
                if out.tell() % (64 * 1024**2) == 0:
                    print(path.name, out.tell() // 1024**2, 'MiB')
    if digest.hexdigest() != expected:
        partial.unlink()
        raise ValueError(f'Ошибка контрольной суммы {path.name}')
    partial.replace(path)


def running():
    conn = http.client.HTTPConnection(HOST, PORT, timeout=2)
    try:
        conn.request('GET', '/_searchlight/ready')
        return conn.getresponse().read(64) == b'Searchlight-local-v1'
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def main():
    if running():
        os.startfile(URL)
        return
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, 'Local\\Searchlight5055')
    if not mutex or ctypes.get_last_error() == 183:
        message('Запуск уже выполняется. Ход загрузки записан в searchlight.log.')
        return
    folder = ROOT / 'models'
    folder.mkdir(exist_ok=True)
    missing = [name for name in FILES if not (folder / name).is_file()]
    if missing:
        choice = message('Скачать недостающие модели с Hugging Face (до 5 ГБ)?\n'
                         'Загрузка может занять несколько минут. Ход загрузки в searchlight.log.\n'
                         'Да — скачать и открыть браузер после загрузки.\n'
                         'Нет — запустить с доступными функциями.', 0x23)
        if choice == 2:
            return
        if choice == 6:
            try:
                for name in missing:
                    print('Downloading', name)
                    download(folder / name, *FILES[name])
            except (OSError, ValueError, http.client.HTTPException) as error:
                message(f'Загрузка прервана. {error}\nДля повтора перезапустите приложение.', 0x30)
    from app import app
    from werkzeug.serving import make_server
    with make_server(HOST, PORT, app, threaded=True) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            os.startfile(URL)
            message(f'Searchlight работает по адресу {URL}\nОставьте это окно открытым.\n'
                    'Для остановки сервера нажмите ОК.')
        finally:
            server.shutdown()


def smoke():
    import llama_cpp, onnxruntime, pymorphy3, tokenizers
    from app import app
    assert pymorphy3.MorphAnalyzer().parse('документы')
    with tempfile.TemporaryDirectory() as folder:
        app.config.update(TESTING=True, DATABASE=Path(folder) / 'test.sqlite')
        client = app.test_client()
        assert client.get('/_searchlight/ready').data == b'Searchlight-local-v1'
        assert client.get('/', follow_redirects=True).status_code == 200
    print('Searchlight OK')


if __name__ == '__main__':
    os.chdir(ROOT)
    smoke() if '--smoke-test' in sys.argv else main()
