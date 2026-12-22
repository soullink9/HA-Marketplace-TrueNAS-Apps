"""A fake TrueNAS that speaks the JSON-RPC websocket API the integration uses, and can be told to misbehave.

``Server`` answers the same calls TrueNAS does (drop connections, send garbage, reject the key, hang, fail jobs).
``Session`` stands in for the aiohttp session Home Assistant hands the integration (conftest.py patches it in), so
nothing ever touches the network. Jobs finish after ``job_checks`` polls of ``core.get_jobs`` rather than after a
time, so tests never wait.
"""

import asyncio
import collections
import copy
import json
import random
import ssl
from types import SimpleNamespace

import aiohttp

# What system.host_id answers: a SHA-256 hex digest, as on a real TrueNAS.
HOST_ID = "5f2b" + "0" * 56 + "c0de"


def new_app(name, **extra):
    """An app.query record."""
    app = {
        "name": name,
        "state": "RUNNING",
        "version": "1.0.0",
        "latest_version": "1.0.0",
        "upgrade_available": False,
        "metadata": {"icon": f"https://example.invalid/{name}.png"},
        "portals": {"Web UI": "http://192.168.1.10:32400/web"},
        "active_workloads": {
            "container_details": [
                {"service_name": name, "id": f"{name}-main-id", "state": "running"},
                {"service_name": "db", "id": f"{name}-db-id", "state": "running"},
            ]
        },
    }
    return app | extra


class Server:
    """The fake TrueNAS. Failure knobs are plain attributes the tests set."""

    def __init__(self, seed=1):
        self.rng = random.Random(seed)
        self.key = "KEY"
        self.up = True
        self.apps = {n: new_app(n) for n in ("plex", "sonarr", "radarr")}
        self.pools = {
            "tank": {
                "name": "tank",
                "size": 10**13,
                "allocated": 4 * 10**12,
                "free": 6 * 10**12,
                "status": "ONLINE",
                "healthy": True,
                "warning": False,
                "status_detail": None,
            }
        }
        self.new_version = None  # set to e.g. "25.10.8" to simulate a pending system update
        self.deny = set()  # methods that answer "Not authorized" (EACCES)
        self.broken = set()  # methods that always fail with a server-side error
        self.drift = None  # function(method, result) -> result, to change the API's shape
        # probabilities (0..1) of misbehaving on any given call
        self.p_conn_fail = self.p_close = self.p_error = self.p_notify = self.p_badjson = self.p_job_fail = 0.0
        self.self_signed = False  # a verified connection fails with a certificate error
        self.hang_connect = False  # connections never complete
        self.host_id = HOST_ID
        self.stats_mode = "ok"  # ok | silent (no events) | error (the event source fails) | garbage
        self.logs = [f"line {i}\n" for i in range(1, 251)]  # every container's log
        self.subscriptions = 0  # live subscriptions, across connections
        self.job_mode = "ok"  # ok | fail | stuck | pruned | fail_if_stopped | wrong_job
        self.job_checks = 2  # core.get_jobs polls before a job finishes
        self.job_percents = [10, 50]  # the progress a running job reports at each check (the last one stays)
        self.changelog = "## 2.0.0\n\n- Better"
        self.jobs = {}
        self.next_job = 1
        self.counts = collections.Counter()
        self.last_url = None
        self.open = 0
        self.max_open = 0

    # --- aiohttp-like session ---
    def ws_connect(self, url, verify_ssl=False, **kwargs):
        """What ``session.ws_connect`` does."""
        assert url.startswith("wss://"), url
        self.last_url = url
        return _Connection(self, verify_ssl)

    # --- jobs ---
    def _job_state(self, job):
        if self.job_mode == "stuck" or job["checks"] < self.job_checks:
            return "RUNNING"
        return "FAILED" if job["fail"] else "SUCCESS"

    def settle(self):
        """Apply the result of every finished job to the app it belonged to."""
        for job in self.jobs.values():
            if job.get("done") or self._job_state(job) == "RUNNING":
                continue
            job["done"] = True
            app = self.apps.get(job["app"])
            if not app:
                continue
            if self._job_state(job) == "FAILED":
                app["state"] = {"app.stop": "STOPPED", "app.upgrade": "RUNNING"}.get(job["method"], "CRASHED")
            elif job["method"] == "app.stop":
                app["state"] = "STOPPED"
            else:
                app["state"] = "RUNNING"
                if job["method"] == "app.upgrade":
                    app["version"], app["upgrade_available"] = app["latest_version"], False

    # --- the API ---
    def handle(self, ws, msg):
        """Answer one JSON-RPC request."""
        method, params, msg_id = msg["method"], msg.get("params", []), msg["id"]

        def ok(result):
            return {"jsonrpc": "2.0", "id": msg_id, "result": result}

        def err(text, errname="EFAULT", errno=14):
            # TrueNAS's shape: a generic message, with the real reason and error name in "data".
            data = {"error": errno, "errname": errname, "reason": text, "trace": None, "extra": None}
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32001, "message": "Method call error", "data": data},
            }

        if method == "auth.login_with_api_key":
            ws.authed = bool(params) and params[0] == self.key
            self.counts["login_ok" if ws.authed else "login_fail"] += 1
            return ok(ws.authed)
        if not ws.authed:
            return err("Not authenticated")
        if method in self.deny:
            return err("Not authorized", "EACCES", 13)
        if method in self.broken:
            return err("Internal error")
        if self.rng.random() < self.p_error:
            return err("Internal error")
        self.settle()
        if method == "app.query":
            result = [dict(a) for a in self.apps.values()]
            if params:  # a filter such as [["name", "=", "plex"]]
                result = [a for a in result if all(a.get(k) == v for k, _, v in params[0])]
        elif method == "pool.query":
            result = [dict(p) for p in self.pools.values()]
        elif method == "system.version_short":
            result = "25.10.7"
        elif method == "update.status":
            new = {"version": self.new_version, "manifest": {}} if self.new_version else None
            result = {"code": "NORMAL", "status": {"new_version": new}}
        elif method == "webui.main.dashboard.sys_info":
            result = {"hostname": "thevault", "version": "TrueNAS-25.10.7", "codename": "Goldeye", "license": None}
        elif method == "truenas.is_ix_hardware":
            result = False
        elif method == "system.host_id":
            result = self.host_id
        elif method == "app.upgrade_summary":
            app = self.apps.get(params[0])
            if app is None or not app["upgrade_available"]:
                return err(f"No upgrade available for {params[0]!r}")
            result = {"upgrade_version": app["latest_version"], "changelog": self.changelog}
        elif method in ("app.start", "app.stop", "app.redeploy", "app.upgrade"):
            app = self.apps.get(params[0])
            if app is None:
                return err("App not found")
            job_id, self.next_job = self.next_job, self.next_job + 1
            fail = (
                self.job_mode == "fail"
                or self.rng.random() < self.p_job_fail
                or (self.job_mode == "fail_if_stopped" and method == "app.stop" and app["state"] == "STOPPED")
            )
            self.jobs[job_id] = {"checks": 0, "method": method, "app": params[0], "fail": fail}
            app["state"] = "DEPLOYING"
            self.counts["jobs_started"] += 1
            return ok(job_id)
        elif method == "core.subscribe":
            name = params[0]
            ws.subs.add(name)
            self.subscriptions += 1
            ws.after.extend(self._events(name))
            return ok(name)  # TrueNAS answers with a uuid; the name works as well here
        elif method == "core.unsubscribe":
            if params[0] in ws.subs:
                ws.subs.discard(params[0])
                self.subscriptions -= 1
            return ok(None)
        elif method == "core.get_jobs":
            job_id = params[0][0][2]
            job = self.jobs.get(job_id)
            self.counts["get_jobs"] += 1
            if job is not None:
                job["checks"] += 1
            if job is None or (self.job_mode == "pruned" and self._job_state(job) != "RUNNING"):
                result = []
            elif self.job_mode == "wrong_job":  # some other job's record
                result = [{"id": job_id + 1000, "state": "SUCCESS", "error": None}]
            else:
                state = self._job_state(job)
                percent = self.job_percents[min(job["checks"], len(self.job_percents)) - 1]
                progress = {"percent": percent, "description": None, "extra": None}
                result = [
                    {"id": job_id, "state": state, "progress": progress, "error": "boom" if job["fail"] else None}
                ]
        else:
            return err("Method not found")
        if self.drift:
            result = self.drift(method, copy.deepcopy(result))
        return ok(result)

    def _events(self, name):
        """The frames an event source sends straight after subscribing."""

        def event(fields):
            return {
                "jsonrpc": "2.0",
                "method": "collection_update",
                "params": {"msg": "added", "collection": name, "fields": fields},
            }

        def failed(reason):
            error = {"error": 22, "errname": "EINVAL", "reason": reason, "trace": None, "extra": None}
            return {"jsonrpc": "2.0", "method": "notify_unsubscribed", "params": {"collection": name, "error": error}}

        source, _, arg = name.partition(":")
        if source == "app.container_log_follow":
            arg = json.loads(arg)
            app = self.apps.get(arg["app_name"])
            if app is None or app["state"] == "STOPPED":
                return [failed("Unable to retrieve logs of stopped app")]
            lines = self.logs[-arg["tail_lines"] :]
            return [
                event({"data": f"{arg['container_id']} {line}", "timestamp": "2026-11-28 12:00:00+00:00"})
                for line in lines
            ]
        if self.stats_mode == "silent":
            return []
        if self.stats_mode == "error":
            return [failed("Apps are not available")]
        if self.stats_mode == "garbage":
            return [event({"nonsense": True} if source == "app.stats" else ["nonsense"])]
        if source == "app.stats":
            stats = []
            for app in self.apps.values():
                running = app.get("state") == "RUNNING"
                networks = [
                    {"interface_name": "eth0", "rx_bytes": 2048, "tx_bytes": 1024},
                    {"interface_name": "ix-internal", "rx_bytes": 100, "tx_bytes": 50},
                ]
                stats.append(
                    {
                        "app_name": app["name"],
                        "cpu_usage": 12.5 if running else 0,
                        "memory": 256 * 2**20 if running else 0,
                        "networks": networks if running else [],
                        "blkio": {"read": 0, "write": 0},
                    }
                )
            return [event(stats)]
        if source == "reporting.realtime":
            sample = {
                "cpu": {"cpu": {"usage": 23.4, "temp": 41}, "cpu0": {"usage": 20.0, "temp": 41}},
                "memory": {
                    "physical_memory_total": 32 * 2**30,
                    "physical_memory_available": 24 * 2**30,
                    "arc_size": 12 * 2**30,
                },
                "interfaces": {
                    "enp1s0": {
                        "link_state": "LINK_STATE_UP",
                        "speed": 1000,
                        "received_bytes_rate": 5000.0,
                        "sent_bytes_rate": 2500.0,
                    },
                    "enp2s0": {
                        "link_state": "LINK_STATE_DOWN",
                        "speed": 0,
                        "received_bytes_rate": 0,
                        "sent_bytes_rate": 0,
                    },
                },
            }
            return [event(sample)]
        return [failed("No such event source")]


class _Connection:
    """Async context manager returned by ``ws_connect``."""

    def __init__(self, server, verify_ssl):
        self.server, self.verify_ssl = server, verify_ssl

    async def __aenter__(self):
        await asyncio.sleep(0)
        s = self.server
        s.counts["connect"] += 1
        if not s.up or s.rng.random() < s.p_conn_fail:
            raise aiohttp.ClientConnectionError("Cannot connect to host")
        if s.self_signed and self.verify_ssl:
            key = SimpleNamespace(host="nas", port=443, ssl=True)
            raise aiohttp.ClientConnectorCertificateError(key, ssl.SSLCertVerificationError("self-signed"))
        if s.hang_connect:
            await asyncio.Event().wait()  # until the caller's timeout cancels it
        s.open += 1
        s.max_open = max(s.max_open, s.open)
        self.ws = _Socket(s)
        return self.ws

    async def __aexit__(self, *exc):
        self.server.open -= 1
        self.server.subscriptions -= len(self.ws.subs)  # closing the socket ends its subscriptions
        self.ws.closed = True


class _Socket:
    """The websocket. Replies are queued by ``send_json`` and handed out by ``receive_json``."""

    def __init__(self, server):
        self.server = server
        self.queue = collections.deque()
        self.authed = False
        self.closed = False
        self.subs = set()  # event sources subscribed to on this socket
        self.after = []  # event frames to send after the reply being built

    async def send_json(self, msg):
        s = self.server
        s.counts["rpc"] += 1
        s.counts[msg["method"]] += 1
        if s.rng.random() < s.p_notify:  # a push notification that isn't the answer
            self.queue.append({"jsonrpc": "2.0", "method": "collection_update", "params": {}})
        if s.rng.random() < s.p_close:
            self.queue.append("CLOSE")
            return
        if s.rng.random() < s.p_badjson:
            self.queue.append("BADJSON")
            return
        self.queue.append(s.handle(self, msg))
        self.queue.extend(self.after)
        self.after.clear()

    async def receive_json(self, timeout=None):
        await asyncio.sleep(0)  # real sockets yield to the event loop
        if not self.queue:  # nothing more is coming: aiohttp would wait out the timeout, then raise this
            raise TimeoutError
        item = self.queue.popleft()
        if item == "CLOSE":
            raise TypeError("Received message 257:None is not WSMsgType.TEXT")
        if item == "BADJSON":
            raise ValueError("Expecting value")
        return item


class Session:
    """Stands in for the aiohttp client session Home Assistant hands out (with or without certificate checks)."""

    def __init__(self, server, verify_ssl):
        self.server = server
        self.verify_ssl = verify_ssl

    def ws_connect(self, url, **kwargs):
        return self.server.ws_connect(url, verify_ssl=self.verify_ssl, **kwargs)
