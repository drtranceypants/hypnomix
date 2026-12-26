"""The small web servers HypnoMix runs on this computer (the app, the review page).

    LocalServer(("127.0.0.1", port), handler)    a ThreadingHTTPServer that refuses a port someone else already holds

On macOS and Linux the usual "reuse the address" option is safe (it only lets a server start again while the old
connections are closing, and a second bind to a port in use still fails). On Windows the same option lets a second
program take a port that is in use, so there the option is left off: a plain bind to a port in use fails, and a restart
may need a short wait while old connections close.
"""
import os
import socketserver
from http.server import ThreadingHTTPServer


def _windows():
    return os.name == "nt"


class LocalServer(ThreadingHTTPServer):
    # How many connections may wait to be taken. Python's own 5 is too few: a page opens six at once, and on a busy
    # computer the rest hung for seconds or were reset (seen on macOS), so a page came up with a script missing.
    request_queue_size = 128

    def __init__(self, *args, **kw):
        self.allow_reuse_address = not _windows()        # read by server_bind, which the base class calls from here
        super().__init__(*args, **kw)

    def server_bind(self):
        # Not HTTPServer's: it asks the resolver for this computer's name (socket.getfqdn), which can take half a minute or
        # more on a slow resolver, before the app listens. Nothing here uses the name.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[0], self.server_address[1]
