"""Minimal JSON-RPC client for nomosd (Litecoin-style RPC, cookie or password auth).

Standard library only, so the launcher runs on a fresh Python install.
"""

import base64
import json
import os
import sys
import urllib.error
import urllib.request

DEFAULT_PORTS = {"main": 7332, "test": 17332, "regtest": 17443}
CHAIN_SUBDIR = {"main": "", "test": "testnet", "regtest": "regtest"}
CHAIN_FLAG = {"main": [], "test": ["-testnet"], "regtest": ["-regtest"]}


class RPCError(RuntimeError):
    def __init__(self, method, code, message):
        super().__init__(f"{method}: {message}")
        self.code = code
        self.message = message


def default_datadir():
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA", ""), "Nomos")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/Nomos")
    return os.path.expanduser("~/.nomos")


def cookie_path(chain, datadir=None):
    return os.path.join(datadir or default_datadir(), CHAIN_SUBDIR[chain], ".cookie")


class RPC:
    """Call nomosd. Re-reads the cookie on every auth failure, because nomosd
    writes a fresh cookie each time it starts."""

    def __init__(self, chain="main", host="127.0.0.1", port=None, user=None, password=None,
                 datadir=None, wallet=None, timeout=30):
        self.chain, self.host = chain, host
        self.port = port or DEFAULT_PORTS[chain]
        self.user, self.password = user, password
        self.datadir, self.wallet, self.timeout = datadir, wallet, timeout
        self.n = 0

    def for_wallet(self, name):
        return RPC(self.chain, self.host, self.port, self.user, self.password, self.datadir, name, self.timeout)

    def _auth(self):
        if self.user:
            pair = f"{self.user}:{self.password or ''}"
        else:
            try:
                with open(cookie_path(self.chain, self.datadir)) as f:
                    pair = f.read().strip()
            except OSError:
                raise ConnectionError("nomosd is not running (no RPC cookie found)")
        return "Basic " + base64.b64encode(pair.encode()).decode()

    def __call__(self, method, *params):
        self.n += 1
        url = f"http://{self.host}:{self.port}/"
        if self.wallet is not None:
            url += "wallet/" + urllib.request.quote(self.wallet)
        body = json.dumps({"jsonrpc": "1.0", "id": self.n, "method": method, "params": list(params)}).encode()
        req = urllib.request.Request(url, body, {"Authorization": self._auth(), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                reply = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise ConnectionError("nomosd refused the RPC credentials")
            try:
                reply = json.load(e)
            except ValueError:
                raise ConnectionError(f"nomosd HTTP error {e.code}")
        except (urllib.error.URLError, OSError) as e:
            raise ConnectionError(f"cannot reach nomosd on port {self.port}: {e}")
        if reply.get("error"):
            err = reply["error"]
            raise RPCError(method, err.get("code"), err.get("message"))
        return reply["result"]

    def alive(self):
        try:
            self("getblockcount")
            return True
        except (ConnectionError, RPCError):
            return False
