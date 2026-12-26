"""What the Listening Zone's tests share: test tones made here, a small library, and the app's own server on a free port."""
import http.client
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import remix_desk as RD
from hypnomix.app import server as SV
from hypnomix.app import studio_link as SL


def tone(path, seconds=2.0, hz=220.0, rate=8000, age=60, **kind):
    """A quiet test tone, last changed `age` seconds ago."""
    path.parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(int(seconds * rate)) / rate
    sf.write(str(path), 0.1 * np.sin(2 * np.pi * hz * t), rate, **({"format": "AIFF"} if path.suffix == ".aif" else {}), **kind)
    os.utime(path, (time.time() - age,) * 2)
    return path


class Library:
    """Mix in before unittest.TestCase: `self.renders` is the renders folder, `self.work` HypnoMix's own, `self.port` the app."""

    def start(self):
        td = tempfile.TemporaryDirectory(prefix="hypnomix-listening-", ignore_cleanup_errors=True) if sys.version_info >= (3, 10) \
            else tempfile.TemporaryDirectory(prefix="hypnomix-listening-")
        self.addCleanup(td.cleanup)
        self.root = Path(td.name).resolve()
        self.renders, self.work, self.project = self.root / "HypnoMix", self.root / "work", self.root / "project"
        for d in (self.renders, self.work, self.project):
            d.mkdir()
        self.program = None
        for p in (mock.patch.dict(os.environ, HYPNOMIX_RENDERS=str(self.renders), HYPNOMIX_HOME=str(self.root / "home"),
                                  HYPNOMIX_APP_HOME=str(self.work), HYPNOMIX_USER_HOME=str(self.root / "user")),
                  mock.patch.object(RD, "find_program", lambda program="t3": self.program)):
            p.start()
            self.addCleanup(p.stop)
        self.srv = SV.LocalServer(("127.0.0.1", 0), None)
        self.port = self.srv.server_address[1]
        self.srv.RequestHandlerClass = SV.make_handler(self.port)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.studio = SL.link(self.port, SV._READ_WATCHDOG)
        self.desk = self.studio.desk
        self.addCleanup(self.stop)

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.desk.stop("page")
        SL._LINKS.pop(self.port, None)

    def raw(self, method, route, body=None, headers=None, token=True):
        """(status, headers, bytes) of one request below /api/remix/."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            c.request(method, "/api/remix/" + route, body, {**({"X-Hypnomix": SV.TOKEN} if token else {}), **(headers or {})})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()

    def ask(self, method, route, body=None, headers=None, token=True):
        """(status, the answer)"""
        status, _, data = self.raw(method, route, None if body is None else json.dumps(body), headers, token)
        return status, json.loads(data)

    def ok(self, method, route, body=None):
        status, answer = self.ask(method, route, body)
        self.assertIn(status, (200, 201), answer)
        return answer
