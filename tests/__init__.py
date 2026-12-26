"""The test package. Importing it first moves the run onto temporary folders: see tests/_isolate.py."""
import socketserver

from . import _isolate  # noqa: F401

# Many tests serve the app's pages with a plain ThreadingHTTPServer. Python lets only 5 connections wait to be taken, a page
# opens six at once, and on a busy Mac the rest are reset: the page then comes up without one of its scripts and the test
# waits for it in vain (seen in CI). The app's own servers set theirs themselves: hypnomix/core/serve.py, checked in
# tests/test_v111_breakit_platforms.py.
socketserver.TCPServer.request_queue_size = 128
