"""Build the portable Windows x64 distribution from the repository root."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
cache = Path('build')
cache.mkdir(exist_ok=True)
target = cache / 'Searchlight'
if target.exists():
    shutil.rmtree(target)
runtime = target / 'runtime'
runtime.mkdir(parents=True)
python = cache / 'py.zip'
if not python.exists():
    urllib.request.urlretrieve('https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip', python)
if hashlib.sha256(python.read_bytes()).hexdigest() != '009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b':
    raise ValueError('Invalid Python archive')
with zipfile.ZipFile(python) as archive:
    archive.extractall(runtime)
(runtime / 'python311._pth').write_text('python311.zip\n.\n..\nLib/site-packages\nimport site\n')
args = ['--only-binary=:all:', '--platform', 'win_amd64', '--python-version', '3.11',
        '--implementation', 'cp', '--abi', 'cp311']
wheels = cache / 'wheels'
pip = [sys.executable, '-m', 'pip']
if '--offline' not in sys.argv:
    if wheels.exists():
        shutil.rmtree(wheels)
    subprocess.run(pip + ['download', '-d', wheels, '-r', 'windows/requirements.txt'] + args, check=True)
subprocess.run(pip + ['install', '--no-deps', '--no-index', '--no-compile', '--target',
                       runtime / 'Lib/site-packages'] + args + sorted(wheels.glob('*.whl')), check=True)
# Discard host-specific CLI wrappers and local wheel paths.
packages = runtime / 'Lib/site-packages'
for metadata in packages.glob('*.dist-info/direct_url.json'):
    metadata.unlink()
for scripts in ('bin', 'Scripts'):
    if (packages / scripts).is_dir():
        shutil.rmtree(packages / scripts)
subprocess.run(['go', 'build', '-trimpath', '-ldflags=-s -w -H=windowsgui',
                '-o', target / 'Searchlight.exe', 'windows/main.go'], check=True,
               env=dict(os.environ, GOOS='windows', GOARCH='amd64', CGO_ENABLED='0'))
for module in 'app claims dialogue local_ollama multirag pdf_text rag rerank semantic'.split():
    shutil.copy(module+'.py', target)
for directory in ('templates', 'static'):
    shutil.copytree(directory, target / directory, ignore=shutil.ignore_patterns('.DS_Store'))
shutil.copy('windows/start.py', target / 'desktop.py')
shutil.copy('examples/Пример.txt', target)
shutil.copy('README.md', target)
Path('dist').mkdir(exist_ok=True)
shutil.make_archive('dist/Searchlight-Windows-x64', 'zip', cache, 'Searchlight')
