"""Exercise the actual sandbox in headless Chromium without a server or Internet."""

import hashlib
import json
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'static'
ORIGIN = 'http://127.0.0.1:8080'


def bundle():
    source = (ROOT / 'src/lib/pyodide/pyodideSandboxHost.ts').read_text()
    runner = (ROOT / 'src/lib/pyodide/runner.js').read_text()
    source = source.replace("import runner from './runner.js?raw';", f'const runner = {json.dumps(runner)};')
    digest = hashlib.sha256((STATIC / 'pyodide/offline.json').read_bytes()).hexdigest()
    source = source.replace('declare const LOCALAI_RUNTIME_DIGEST: string;', f'const LOCALAI_RUNTIME_DIGEST = "{digest}";')
    return subprocess.run(
        ['node_modules/.bin/esbuild', '--loader=ts', '--format=iife', '--global-name=local'],
        input=source,
        text=True,
        capture_output=True,
        check=True,
        cwd=ROOT,
    ).stdout


def main():
    js = bundle()
    unexpected = []
    damaged = None

    def respond(route):
        url = urlsplit(route.request.url)
        if not route.request.url.startswith(ORIGIN + '/'):
            unexpected.append(url.hostname)
            return route.abort()
        if url.path == '/':
            return route.fulfill(content_type='text/html', body='<html><body></body></html>')
        if url.path == damaged:
            return route.fulfill(body=b'incomplete local copy')
        if url.path == '/sandbox.html' or url.path.startswith('/pyodide/'):
            return route.fulfill(path=STATIC / url.path.lstrip('/'))
        unexpected.append(url.path)
        route.abort()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True,
            channel=None if Path(playwright.chromium.executable_path).exists() else 'chrome',
        )
        page = browser.new_page()
        page.route('**/*', respond)
        page.goto(ORIGIN)
        page.add_script_tag(content=js)
        page.evaluate("window.host = new local.PyodideSandboxHost()")

        def run(code, packages=None):
            return page.evaluate(
                """({code, packages}) => new Promise(resolve => {
                    host.onmessage = e => resolve(e.data);
                    host.postMessage({id: 'test', code, packages});
                })""",
                {'code': code, 'packages': packages or []},
            )

        output = run('print("hello")\nx=6\nx*7')
        assert output['stdout'].strip() == 'hello' and output['result'] == '42', output
        print('PASS arithmetic, stdout and expression results')
        for damaged in ('/pyodide/offline.json', '/pyodide/pyodide.js', '/pyodide/python_stdlib.zip'):
            assert 'checksum mismatch' in run('42')['stderr']
            assert page.locator('iframe').count() == 0
        damaged = None
        print('PASS incomplete runtime files rejected before execution')
        error = run('print(x)')
        assert 'NameError' in error['stderr'], error
        output = run('1 / 0')
        assert 'ZeroDivisionError' in output['stderr'], output
        print('PASS fresh globals and Python errors')
        output = run("""
import js
print(js.origin)
try:
    await js.fetch('https://offline.invalid/')
except Exception:
    print('fetch blocked')
try:
    request = js.XMLHttpRequest.new()
    request.open('GET', 'http://127.0.0.1:8080/api/config', False)
    request.send()
except Exception:
    print('XHR blocked')
""")
        assert output['stdout'].splitlines() == ['null', 'fetch blocked', 'XHR blocked'], output
        assert not unexpected, unexpected
        print('PASS opaque origin and no network requests')

        def fs(job):
            return page.evaluate(
                """(job) => new Promise(resolve => {
                    host.onmessage = e => resolve(e.data);
                    if (job.text) job.files = [{name: job.name, data: new TextEncoder().encode(job.text).buffer}];
                    host.postMessage({id: 'file', ...job});
                })""",
                job,
            )

        assert 'error' in fs({'type': 'fs:upload', 'name': '../private', 'text': 'bad'})
        assert 'error' in fs({'type': 'fs:mkdir', 'path': '/tmp'})
        assert 'error' in fs({'type': 'fs:mkdir', 'path': '/mnt/uploads/missing/name'})
        assert 'error' in fs({'type': 'fs:mkdir', 'path': '/mnt/uploads//x'})
        assert fs({'type': 'fs:mkdir', 'path': '/mnt/uploads/data'})['success']
        assert 'error' in fs({'type': 'fs:upload', 'name': 'data', 'text': 'conflict'})
        assert fs({'type': 'fs:upload', 'dir': '/mnt/uploads/data', 'name': 'n', 'text': '1'})['success']
        assert fs({'type': 'fs:list', 'path': '/mnt/uploads/data'})['entries'][0]['size'] == 1
        assert fs({'type': 'fs:delete', 'path': '/mnt/uploads/data'})['success']
        assert 'error' in fs({'type': 'fs:upload', 'dir': '/mnt/uploads/data', 'name': 'n', 'text': '1'})
        assert 'error' in fs({'type': 'fs:upload', 'name': 'x' * 256, 'text': '1'})
        assert 'error' in fs({'type': 'fs:upload', 'files': [{'name': 'bad', 'data': 1}]})
        assert 'at most' in run(' ' * 262145)['stderr']
        for i in range(100):
            assert fs({'type': 'fs:mkdir', 'path': f'/mnt/uploads/batch{i}'})['success']
        assert 'error' in fs({'type': 'fs:mkdir', 'path': '/mnt/uploads/extra'})
        assert 'error' in fs({'type': 'fs:upload', 'name': 'extra', 'text': '1'})
        assert len(fs({'type': 'fs:list'})['entries']) == 100
        page.evaluate("host.terminate(); window.host = new local.PyodideSandboxHost()")
        print('PASS bounded code, nested uploads, input limits and atomic failure')
        assert fs({'type': 'fs:upload', 'name': 'numbers.csv', 'text': '10,32'})['success']
        output = run("""
from pathlib import Path
path = Path('/mnt/uploads/numbers.csv')
result = sum(int(s) for s in path.read_text().split(','))
path.write_text('changed')
Path('/mnt/output/answer.txt').write_text(str(result))
print(result)
""")
        assert output['stdout'].splitlines() == [
            '42',
            'data:application/octet-stream;name=answer.txt;base64,NDI=',
        ], output
        output = run("from pathlib import Path\nprint(Path('/mnt/uploads/numbers.csv').read_text())")
        assert output['stdout'].strip() == '10,32', output
        assert fs({'type': 'fs:delete', 'path': '/mnt/uploads/numbers.csv'})['success']
        assert not fs({'type': 'fs:list'})['entries']
        print('PASS selected CSV input, output file, fresh copies and virtual paths')
        output = run('print(1)', ['not-installed'])
        assert 'not staged' in output['stderr'], output
        packages = json.loads((STATIC / 'pyodide/offline.json').read_text())['packages']
        if 'black' in packages:
            output = run('import black\nblack.format_str("x=1", mode=black.Mode())', ['black'])
            assert output.get('result', '').strip() == 'x = 1', output
            print('PASS local Black code formatting')
        if 'numpy' in packages:
            damaged = '/pyodide/' + packages['numpy']['file_name']
            assert 'checksum mismatch' in run('import numpy', ['numpy'])['stderr']
            damaged = None
            output = run('import numpy as np\nprint(np.sum([2, 3]))', ['numpy'])
            assert output['stdout'].strip() == '5', output
            print('PASS optional local NumPy wheel')
        if 'pandas' in packages:
            output = run("import pandas as pd\nprint(pd.Series([5, 8]).sum())", ['pandas'])
            assert output['stdout'].strip() == '13', output
            print('PASS optional local pandas wheel')
        if 'matplotlib' in packages:
            output = run('plt.plot([1, 2, 3])\nplt.show()', ['matplotlib'])
            assert 'data:image/png;base64,' in output['stdout'], output.get('stderr', '')[:350]
            print('PASS optional local plotting')
        replies = page.evaluate("""() => new Promise(resolve => {
            const results = {};
            host.onmessage = ({data}) => {
                results[data.id] = data.stderr;
                if (Object.keys(results).length === 2) resolve(results);
            };
            host.postMessage({id: 'active', code: 'while True: pass'});
            host.postMessage({id: 'other', type: 'cancel'});
            host.postMessage({id: 'waiting', code: 'print(7)'});
            host.postMessage({id: 'active', type: 'cancel'});
        })""")
        assert replies == {'waiting': 'A local calculation is already running.', 'active': 'Python stopped.'}, replies
        assert run('7 * 6')['result'] == '42'
        print('PASS one active calculation, scoped cancellation and immediate rerun')
        output = run('while True: pass')
        assert 'stopped after' in output['stderr'], output
        assert run('0')['result'] == '0'
        assert page.locator('iframe').count() == 0
        assert not unexpected, unexpected
        print('PASS timeout, cleanup and subsequent run')
        browser.close()


if __name__ == '__main__':
    main()
