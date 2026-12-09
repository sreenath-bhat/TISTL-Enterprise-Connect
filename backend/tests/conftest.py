import json
import os

import pytest
import requests


def _base():
    url = os.environ.get("REACT_APP_BACKEND_URL")
    if not url:
        for line in open("/app/frontend/.env"):
            if line.startswith("REACT_APP_BACKEND_URL="):
                url = line.split("=", 1)[1].strip()
    return url.rstrip("/") + "/api"


BASE = _base()


@pytest.fixture(scope="session")
def tokens():
    return json.load(open("/tmp/tokens.json"))


class Client:
    def __init__(self, token):
        self.s = requests.Session()
        if token:
            self.s.headers["Authorization"] = f"Bearer {token}"

    def get(self, p, **kw):
        return self.s.get(BASE + p, timeout=30, **kw)

    def post(self, p, json=None, **kw):
        return self.s.post(BASE + p, json=json if json is not None else {}, timeout=30, **kw)

    def patch(self, p, json=None, **kw):
        return self.s.patch(BASE + p, json=json or {}, timeout=30, **kw)


@pytest.fixture(scope="session")
def c(tokens):
    return {r: Client(v["token"]) for r, v in tokens.items()} | {"anon": Client(None)}
