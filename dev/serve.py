"""Dev server for the panel harness with HA-like static path mapping.

Maps /trip_count/* to the integration's static directory so panel.js is
loaded from the exact URL it uses inside Home Assistant / FumihaHub.

Usage: python dev/serve.py [port]   (default 8766, serves the repo root)
"""

import functools
import http.server
import os
import sys

DEV_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(DEV_DIR)
STATIC_DIR = os.path.join(REPO_ROOT, "custom_components", "trip_count", "static")
WWW_DIR = os.path.join(REPO_ROOT, "custom_components", "trip_count", "www")
STATIC_PREFIX = "/trip_count/"


class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if clean.startswith(STATIC_PREFIX):
            rel = clean[len(STATIC_PREFIX) :]
            if rel.startswith("www/"):
                return os.path.join(WWW_DIR, *rel[len("www/") :].split("/"))
            return os.path.join(STATIC_DIR, *rel.split("/"))
        return super().translate_path(path)


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8766
    handler = functools.partial(Handler, directory=REPO_ROOT)
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as srv:
        bound = srv.server_address[1]
        # flush=True: the DOM tests parse this line to learn the bound
        # port when serve.py is called with "0".
        print(
            f"serving {REPO_ROOT} on http://127.0.0.1:{bound}/dev/index.html",
            flush=True,
        )
        srv.serve_forever()


if __name__ == "__main__":
    main()
