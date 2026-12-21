#!/usr/bin/env python3
"""A minimal Marionette client -- enough to drive Firefox, with no dependencies.

WHY NOT SELENIUM. This repository installs nothing. Marionette is Firefox's own
remote protocol, spoken over a TCP socket as length-prefixed JSON, and the few
commands a UI check needs fit in a page. Using it directly keeps the harness
runnable on a host with only Firefox and the standard library, which is the same
constraint Studio itself accepts.

WHAT IT DRIVES: a REAL Firefox process, headless, with real pointer and key
events through the WebDriver Actions API. It is not a DOM simulator -- a check
that passes here passed in the browser's own event, layout and Canvas code.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import socket
import subprocess
import tempfile
import time

FIREFOX = os.environ.get("FIREFOX", shutil.which("firefox") or "/usr/bin/firefox")


class BrowserError(RuntimeError):
    pass


class Marionette:
    """One Firefox, one session, synchronous commands."""

    def __init__(self, port=2828, headless=True, width=1600, height=1000,
                 verbose=False):
        self.port = port
        self.headless = headless
        self.size = (width, height)
        self.verbose = verbose
        self.proc = None
        self.sock = None
        self.profile = None
        self._id = 0

    # ------------------------------------------------------------ setup --
    def start(self, timeout=60):
        self.profile = pathlib.Path(tempfile.mkdtemp(prefix="studio-profile-"))
        # A profile that does nothing but run this page: no updates, no
        # telemetry, no network. The check must not depend on anything remote.
        (self.profile / "user.js").write_text("\n".join([
            'user_pref("marionette.port", %d);' % self.port,
            'user_pref("app.update.auto", false);',
            'user_pref("app.update.enabled", false);',
            'user_pref("browser.shell.checkDefaultBrowser", false);',
            'user_pref("datareporting.healthreport.uploadEnabled", false);',
            'user_pref("datareporting.policy.dataSubmissionEnabled", false);',
            'user_pref("toolkit.telemetry.enabled", false);',
            'user_pref("network.dns.offline-localhost", false);',
            'user_pref("browser.startup.homepage", "about:blank");',
            'user_pref("browser.startup.page", 0);',
            'user_pref("dom.disable_beforeunload", true);',
            "",
        ]))
        argv = [FIREFOX, "--marionette", "--no-remote",
                "--profile", str(self.profile),
                "--window-size", f"{self.size[0]},{self.size[1]}"]
        if self.headless:
            argv.insert(1, "--headless")
        self.proc = subprocess.Popen(
            argv, stdout=subprocess.DEVNULL,
            stderr=None if self.verbose else subprocess.DEVNULL,
            env={**os.environ, "MOZ_MARIONETTE_PORT": str(self.port)})

        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise BrowserError(
                    f"Firefox exited with {self.proc.returncode} before "
                    f"Marionette came up")
            try:
                s = socket.create_connection(("127.0.0.1", self.port), 2)
            except OSError:
                time.sleep(0.25)
                continue
            s.settimeout(120)
            self.sock = s
            self._read()                  # the server's handshake
            self.command("WebDriver:NewSession", {
                "capabilities": {"alwaysMatch": {"acceptInsecureCerts": False}}})
            self.command("WebDriver:SetWindowRect",
                         {"width": self.size[0], "height": self.size[1]})
            return self
        raise BrowserError(f"Marionette did not answer on {self.port} in "
                           f"{timeout}s")

    def stop(self):
        try:
            if self.sock:
                try:
                    self.command("WebDriver:DeleteSession", {})
                except Exception:
                    pass
                self.sock.close()
        finally:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(10)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            if self.profile and self.profile.exists():
                shutil.rmtree(self.profile, ignore_errors=True)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    # --------------------------------------------------------- protocol --
    def _read(self):
        """One `<length>:<json>` frame."""
        digits = b""
        while True:
            ch = self.sock.recv(1)
            if not ch:
                raise BrowserError("Firefox closed the Marionette connection")
            if ch == b":":
                break
            digits += ch
        want = int(digits)
        buf = b""
        while len(buf) < want:
            chunk = self.sock.recv(want - len(buf))
            if not chunk:
                raise BrowserError("short Marionette frame")
            buf += chunk
        return json.loads(buf)

    def command(self, name, params=None):
        self._id += 1
        payload = json.dumps([0, self._id, name, params or {}]).encode()
        self.sock.sendall(str(len(payload)).encode() + b":" + payload)
        while True:
            msg = self._read()
            if not isinstance(msg, list) or len(msg) != 4:
                continue
            _, mid, err, result = msg
            if mid != self._id:
                continue
            if err:
                raise BrowserError(
                    f"{name}: {err.get('error')}: {err.get('message')}")
            return result

    # ------------------------------------------------------------- page --
    def navigate(self, url):
        return self.command("WebDriver:Navigate", {"url": url})

    def script(self, body, args=None, timeout=60000):
        """Run JS in the page and return its value. `arguments[0..]` are args.

        A SINGLE-LINE body with no `return` and no statement separator is
        taken for an expression and wrapped in one, which keeps the short
        checks readable. Anything else is used as written, so a multi-line
        body must return its own value -- including an expression whose
        callback contains a `return`, which no heuristic can tell apart from a
        statement block.
        """
        bare = body.strip().rstrip(";").strip()
        if "return" not in bare and ";" not in bare and "\n" not in bare:
            body = "return (" + bare + ")"
        r = self.command("WebDriver:ExecuteScript",
                         {"script": body, "args": args or [],
                          "newSandbox": False, "scriptTimeout": timeout})
        return r.get("value") if isinstance(r, dict) else r

    def async_script(self, body, args=None, timeout=60000):
        """Run JS that calls `done(value)` when finished (the last argument)."""
        self.command("WebDriver:SetTimeouts", {"script": timeout})
        r = self.command("WebDriver:ExecuteAsyncScript",
                         {"script": body, "args": args or [],
                          "newSandbox": False, "scriptTimeout": timeout})
        return r.get("value") if isinstance(r, dict) else r

    def wait_for(self, expr, timeout=30, what=None, poll=0.2):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            try:
                last = self.script(expr)
            except BrowserError as exc:
                last = f"<{exc}>"
            if last:
                return last
            time.sleep(poll)
        raise BrowserError(f"timed out waiting for {what or expr} "
                           f"(last value {last!r})")

    def screenshot(self, path):
        r = self.command("WebDriver:TakeScreenshot",
                         {"full": True, "hash": False})
        import base64
        data = base64.b64decode(r["value"] if isinstance(r, dict) else r)
        pathlib.Path(path).write_bytes(data)
        return path

    def console_errors(self):
        """Errors the page itself recorded. Studio installs the hook; a page
        that threw during startup must not pass a check silently."""
        return self.script("window.__errors || []")

    # ----------------------------------------------------------- input ---
    def pointer(self, actions, origin_selector=None):
        """A pointer sequence. `actions` are dicts the Actions API accepts."""
        return self.command("WebDriver:PerformActions", {"actions": [
            {"type": "pointer", "id": "mouse",
             "parameters": {"pointerType": "mouse"}, "actions": actions}]})

    def keys(self, actions):
        return self.command("WebDriver:PerformActions", {"actions": [
            {"type": "key", "id": "kbd", "actions": actions}]})

    def release(self):
        return self.command("WebDriver:ReleaseActions", {})


def move(x, y, duration=0):
    return {"type": "pointerMove", "x": int(x), "y": int(y),
            "duration": duration, "origin": "viewport"}


def down(button=0):
    return {"type": "pointerDown", "button": button}


def up(button=0):
    return {"type": "pointerUp", "button": button}


def pause(ms):
    return {"type": "pause", "duration": ms}


def key_down(value):
    return {"type": "keyDown", "value": value}


def key_up(value):
    return {"type": "keyUp", "value": value}


if __name__ == "__main__":                      # a self-check of the driver
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else "about:blank"
    with Marionette(verbose="-v" in sys.argv) as b:
        b.navigate(url)
        print("title:", b.script("document.title"))
        print("ua:", b.script("navigator.userAgent"))
