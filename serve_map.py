"""Open the storage map with working "Show in Explorer" buttons.

    py serve_map.py [MAP.html]        default: storage_map.html next to this script

A web page can't start programs, so this serves the map on 127.0.0.1 (a random port, only this PC) and runs
`explorer /select,<file>` (macOS: `open -R`) when you press the button. It never opens or runs the file itself:
folders are opened, and files are only selected in their folder.
Safety: each run makes a secret token that only the served page knows, so other websites can't call it. The
Host header must be 127.0.0.1 or localhost, network (UNC) paths are refused and the path must exist.
Ctrl+C stops it. Standard library only.
"""
import http.server, json, os, secrets, subprocess, sys, webbrowser

S = os.path.dirname(os.path.abspath(__file__))
PAGE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(S, 'storage_map.html')
TOKEN = secrets.token_urlsafe(32)
if not os.path.exists(PAGE):
    sys.exit(f'{PAGE} not found: build it first with  py build_storage_map.py')
with open(PAGE, encoding='utf-8') as fh:
    HTML = fh.read().replace('</head>', f'<script>window.REVEAL_TOKEN={json.dumps(TOKEN)}</script></head>', 1).encode()


def reveal(path):
    """Show `path` in the system file manager without opening the file."""
    if sys.platform == 'win32':
        # explorer.exe always exits with 1, so don't check it
        subprocess.Popen(['explorer', path] if os.path.isdir(path) else ['explorer', '/select,', path])
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', path] if os.path.isdir(path) else ['open', '-R', path])
    else:
        subprocess.Popen(['xdg-open', path if os.path.isdir(path) else os.path.dirname(path)])


class Handler(http.server.BaseHTTPRequestHandler):
    def host_ok(self):
        port = self.server.server_address[1]
        return self.headers.get('Host') in (f'127.0.0.1:{port}', f'localhost:{port}')  # blocks DNS rebinding

    def reply(self, code, body=b'', ctype='text/plain; charset=utf-8'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.host_ok():
            return self.reply(403, b'Forbidden')
        if self.path in ('/', '/index.html', '/storage_map.html'):
            return self.reply(200, HTML, 'text/html; charset=utf-8')
        self.reply(404, b'Not found')

    def do_POST(self):
        if self.path != '/reveal' or not self.host_ok():
            return self.reply(403, b'Forbidden')
        if not secrets.compare_digest(self.headers.get('X-Reveal-Token', ''), TOKEN):
            return self.reply(403, b'Bad token')
        try:
            n = min(int(self.headers.get('Content-Length', 0)), 65536)
            path = os.path.normpath(json.loads(self.rfile.read(n))['path'])
        except (ValueError, KeyError, TypeError):
            return self.reply(400, b'Bad request')
        if path.startswith('\\\\') or path.startswith('//'):
            return self.reply(400, b'Network paths not allowed')
        if not os.path.exists(path):
            return self.reply(404, b'Not found on disk')
        reveal(path)
        self.reply(204)

    def log_message(self, *args):  # keep the console quiet; paths are private
        pass


server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
url = f'http://127.0.0.1:{server.server_address[1]}/'
print(f'Storage map: {url}  (Ctrl+C to stop)')
webbrowser.open(url)
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
