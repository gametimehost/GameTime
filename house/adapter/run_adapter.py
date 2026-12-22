#!/usr/bin/env python3
from http.server import ThreadingHTTPServer
import prefunil
if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', 8788), prefunil.handler).serve_forever()
