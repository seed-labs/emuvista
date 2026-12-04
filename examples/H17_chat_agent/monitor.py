"""E99 read-only Agent observer with the H17 chat dashboard."""
import argparse
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import sys
import threading
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from experiments.E99_virtual_world_with_agents.monitor import Observer, make_handler


def chat_handler(observer):
    class Handler(make_handler(observer)):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path not in ('/', '/app.js'):
                return super().do_GET()
            if urlsplit('http://' + self.headers.get('Host', '')).hostname not in ('127.0.0.1', 'localhost', '::1'):
                self.send_error(403)
                return
            name, content_type = ('index.html', 'text/html') if path == '/' else ('app.js', 'text/javascript')
            data = (HERE / 'dashboard' / name).read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', content_type + '; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)
    return Handler


if __name__ == '__main__':
    os.environ.setdefault('COMPOSE_PROJECT_NAME', 'emuvista-h17')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output')
    parser.add_argument('--port', type=int, default=18320)
    args = parser.parse_args()
    observer = Observer(args.output)
    with ThreadingHTTPServer(('127.0.0.1', args.port), chat_handler(observer)) as server:
        worker = threading.Thread(target=observer.watch, daemon=True)
        worker.start()
        print(f'H17 Agent monitor: http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            observer.stop.set()
            worker.join(timeout=12)
