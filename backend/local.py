import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .service import MAX_PDF, Memory, Service, response


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bedrock", action="store_true")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    client = None
    if args.bedrock:
        import boto3
        client = boto3.client("bedrock-runtime", region_name="us-east-1")
    app = Service(Memory(), client)

    class Handler(BaseHTTPRequestHandler):
        def handle_api(self):
            length = int(self.headers.get("Content-Length", 0))
            if length > MAX_PDF * 2:
                self.send_error(413)
                return
            status, data = response(app, self.command, urlsplit(self.path).path,
                                    dict(self.headers), self.rfile.read(length))
            pdf = isinstance(data, bytes)
            payload = data if pdf else json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/pdf" if pdf else "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = handle_api

    print(f"GovLex API: http://127.0.0.1:{args.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
