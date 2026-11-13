"""Inject-mode egress proxy with no host key (verify runs before push_keys.sh).

Every cage_check / cage_tools probe failed ``net_api_reachable`` on a fresh VM: the proxy
answered the cage's GET /v1/models with its own 502 ("no key on the host side") without
touching the API, so the keyless probe could never see the 401 that proves the
cage -> proxy -> api path. Now that one free GET goes upstream unauthenticated; every
billable request still fails closed, and with a key the real key is injected as before.
"""

from __future__ import annotations

import json
import os
import time

from test_pr7716_review_fixes import _RawUpstream

from pdrl_loop.sandbox import cage_exec as cx
from pdrl_loop.tests.selftest_v2 import _unix_request

_401 = b"HTTP/1.1 401 Unauthorized\r\nrequest-id: req_k\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"


def _egress(tmp_path, up_port, host_env):
    log = tmp_path / "egress.jsonl"
    prof = {
        "tag": "t",
        "egress": {
            "mode": "inject",
            "allow": [],
            "port": 3128,
            "key_env": "ANTHROPIC_API_KEY",
            "log": str(log),
            "upstream": {"host": "127.0.0.1", "port": up_port, "tls": False},
        },
    }
    e = cx.Egress(prof, host_env)
    sock_dir = f"/tmp/pdrl-kl-{os.getpid()}-{time.monotonic_ns() % 10**6}"
    return e, e.start(sock_dir), log


def _get_models(sock):
    # what linux_cage.NET_SCRIPT sends: the in-cage placeholder key, which the proxy drops
    return _unix_request(
        sock,
        b"GET /v1/models HTTP/1.1\r\nHost: 127.0.0.1:3128\r\n"
        b"x-api-key: PDRL_CAGE_PLACEHOLDER\r\nanthropic-version: 2023-06-01\r\n\r\n",
    )


def _post(sock, path):
    return _unix_request(
        sock,
        b"POST " + path + b" HTTP/1.1\r\nHost: 127.0.0.1:3128\r\nContent-Length: 2\r\n\r\n{}",
    )


def test_keyless_models_probe_reaches_the_api_unauthenticated(tmp_path):
    up = _RawUpstream(_401)
    e, sock, log = _egress(tmp_path, up.port, {})
    try:
        assert _get_models(sock).startswith(b"HTTP/1.1 401")
    finally:
        e.stop()
    assert len(up.requests) == 1
    sent = up.requests[0].lower()
    assert sent.startswith(b"get /v1/models ")
    assert b"x-api-key" not in sent and b"authorization" not in sent
    assert b"placeholder" not in sent
    recs = [json.loads(x) for x in log.read_text().splitlines()]
    assert recs[-1]["allowed"] is True and recs[-1]["status"] == 401
    assert recs[-1]["keyless"] is True


def test_keyless_billable_requests_still_fail_closed(tmp_path):
    up = _RawUpstream(_401)
    e, sock, log = _egress(tmp_path, up.port, {"ANTHROPIC_API_KEY": ""})
    try:
        for path in (b"/v1/messages", b"/v1/messages?beta=true", b"/v1/messages/count_tokens"):
            assert _post(sock, path).startswith(b"HTTP/1.1 502"), path
        # a non-allowlisted endpoint is still 403, key or not
        assert _post(sock, b"/v1/files").startswith(b"HTTP/1.1 403")
    finally:
        e.stop()
    assert up.requests == []
    recs = [json.loads(x) for x in log.read_text().splitlines()]
    assert sum(1 for r in recs if r.get("error") == "no key on the host side (inject mode)") == 3


def test_with_a_key_the_real_key_is_injected_and_not_marked_keyless(tmp_path):
    ok = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}"
    up = _RawUpstream(ok)
    e, sock, log = _egress(tmp_path, up.port, {"ANTHROPIC_API_KEY": "sk-ant-REAL"})
    try:
        assert _get_models(sock).startswith(b"HTTP/1.1 200")
    finally:
        e.stop()
    sent = up.requests[0]
    assert b"x-api-key: sk-ant-REAL\r\n" in sent
    assert b"PDRL_CAGE_PLACEHOLDER" not in sent
    recs = [json.loads(x) for x in log.read_text().splitlines()]
    assert "keyless" not in recs[-1]
    assert "sk-ant-REAL" not in log.read_text()  # the egress log never carries the key
