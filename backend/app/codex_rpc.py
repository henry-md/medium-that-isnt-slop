"""A private, stdio-only Codex app-server for each signed-in reader."""

import asyncio
import json
import logging
import os
import re
from contextlib import suppress
from itertools import count
from pathlib import Path
from time import monotonic

# The key is the authenticated local reader ID. No account identifiers from requests.
_servers = {}
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def login_failure(error):
    """Only return known categories. Provider errors can include private response bodies."""
    if not isinstance(error, str):
        return "failed"
    if error == "device auth timed out after 15 minutes":
        return "expired"
    if error == "Login was not completed":
        return "cancelled"
    if error.startswith("device code exchange failed:"):
        return "exchange_failed"
    match = re.match(r"device auth failed with status ([45][0-9]{2})\b", error)
    if match:
        return "poll_http_" + match[1]
    if "error sending request" in error or "connection reset" in error:
        return "network"
    return "failed"


class Unavailable(Exception):
    pass


class Server:
    def __init__(self, uid):
        self.uid = uid
        self.process = None
        self.reader = None
        self.ids = count(1)
        self.pending = {}
        self.threads = {}
        self.lock = asyncio.Lock()
        self.login_id = None
        self.login_error = None
        self.last_signed_in = None
        self.idle = None

    async def connect(self, phases=None):
        async with self.lock:
            if self.process and self.process.returncode is None:
                return
            started = monotonic()
            root = Path(os.environ["CHAT_CODEX_ROOT"])
            if not root.is_absolute():
                raise Unavailable
            home = root / f"reader-{self.uid}"
            home.mkdir(mode=0o700, exist_ok=True, parents=True)
            work = home / "empty"
            work.mkdir(mode=0o700, exist_ok=True)
            # No parent credentials, backend environment, inherited tools or project config.
            self.process = await asyncio.create_subprocess_exec(
                os.getenv("CHAT_CODEX_BIN", "codex"),
                "app-server",
                "-c",
                'cli_auth_credentials_store="file"',
                "-c",
                "features.shell_tool=false",
                cwd=work,
                env={"HOME": str(home), "CODEX_HOME": str(home), "PATH": os.defpath},
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=8 * 1024 * 1024,
            )
            self.reader = asyncio.create_task(self.read(self.process))
            spawned = monotonic()
            if phases is not None:
                phases["spawn_ms"] = round((spawned - started) * 1000)
            try:
                await self.rpc(
                    "initialize",
                    {
                        "clientInfo": {"name": "not_slop", "title": "Not Slop", "version": "1.0.0"},
                        "capabilities": {"experimentalApi": True},
                    },
                )
                await self.write({"method": "initialized", "params": {}})
                if phases is not None:
                    phases["init_ms"] = round((monotonic() - spawned) * 1000)
            except BaseException:
                await self.stop()
                raise

    def touch(self):
        if self.idle:
            self.idle.cancel()
        self.idle = asyncio.get_running_loop().call_later(1200, self.expire)

    def expire(self):
        if not self.pending and not self.threads and _servers.get(self.uid) is self:
            _servers.pop(self.uid)
            asyncio.create_task(self.stop())
        else:
            self.touch()

    async def stop(self):
        if self.idle:
            self.idle.cancel()
        proc = self.process
        if proc and proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 3)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
        if self.reader:
            await self.reader

    async def write(self, message):
        proc = self.process
        if not proc or proc.returncode is not None:
            raise Unavailable
        proc.stdin.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
        await proc.stdin.drain()

    async def rpc(self, method, params):
        rid = next(self.ids)
        future = asyncio.get_running_loop().create_future()
        self.pending[rid] = (method, future)
        try:
            async with asyncio.timeout(15):
                await self.write({"method": method, "params": params, "id": rid})
                return await future
        finally:
            self.pending.pop(rid, None)

    async def read(self, proc):
        try:
            while line := await proc.stdout.readline():
                msg = json.loads(line)
                method = msg.get("method")
                rid = msg.get("id")
                if not method:
                    request, future = self.pending.get(rid, (None, None))
                    if future and not future.done():
                        if "error" in msg:
                            future.set_exception(Unavailable())
                        else:
                            # Completion may already be buffered on the next line, before
                            # the coroutine awaiting the start response gets to resume.
                            if request == "account/login/start":
                                self.login_id = msg["result"]["loginId"]
                                self.login_error = None
                                logger.info("Codex login reader=%d state=pending", self.uid)
                            future.set_result(msg["result"])
                    continue
                params = msg.get("params") or {}
                queue = self.threads.get(params.get("threadId"))
                if method == "account/login/completed":
                    if self.login_id and params.get("loginId") == self.login_id:
                        self.finish_login(
                            None
                            if params.get("success") is True
                            else login_failure(params.get("error"))
                        )
                elif queue is not None and method in {
                    "item/tool/call",
                    "item/agentMessage/delta",
                    "item/completed",
                    "turn/completed",
                }:
                    queue.put_nowait(msg)
                elif rid is not None:
                    # Never grant approval requests, file access, or unrelated tools.
                    await self.write(
                        {"id": rid, "error": {"code": -32601, "message": "Unsupported request"}}
                    )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        finally:
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.kill()
            await proc.wait()
            if self.process is proc:
                self.process = None
                if self.login_id:
                    self.finish_login("interrupted")
                for _, future in self.pending.values():
                    if not future.done():
                        future.set_exception(Unavailable())
                for queue in self.threads.values():
                    queue.put_nowait(None)

    def finish_login(self, error):
        self.login_id = None
        self.login_error = error
        logger.info("Codex login reader=%d state=%s", self.uid, error or "completed")

    async def signed_in(self):
        pending = self.login_id
        result = await self.rpc("account/read", {"refreshToken": False})
        if pending and not self.login_id and not self.login_error and not result.get("account"):
            # A successful completion overtook an earlier signed-out snapshot.
            result = await self.rpc("account/read", {"refreshToken": False})
        signed_in = (result.get("account") or {}).get("type") == "chatgpt"
        if signed_in != self.last_signed_in:
            logger.info("Codex account reader=%d signed_in=%s", self.uid, signed_in)
            self.last_signed_in = signed_in
        return signed_in

    async def login(self):
        async with self.lock:
            if await self.signed_in():
                return {"signed_in": True}
            if self.login_id:
                await self.cancel()
            data = await self.rpc("account/login/start", {"type": "chatgptDeviceCode"})
            if (
                data["type"] != "chatgptDeviceCode"
                or data["verificationUrl"] != "https://auth.openai.com/codex/device"
            ):
                raise Unavailable
            return {"verification_url": data["verificationUrl"], "user_code": data["userCode"]}

    async def cancel(self):
        if self.login_id:
            await self.rpc("account/login/cancel", {"loginId": self.login_id})
            if self.login_id:
                self.finish_login("cancelled")


async def get_server(uid, phases=None):
    if uid not in _servers:
        _servers[uid] = Server(uid)
    server = _servers[uid]
    server.touch()
    await server.connect(phases)
    return server


async def warm(uid):
    """Start a saved session on chat open. Later history polls only reset idle time."""
    server = _servers.get(uid)
    if server and server.process and server.process.returncode is None:
        server.touch()
        return
    home = Path(os.environ["CHAT_CODEX_ROOT"]) / f"reader-{uid}"
    phases = {}
    started = monotonic()
    try:
        if not await asyncio.to_thread((home / "auth.json").is_file):
            return
        server = await get_server(uid, phases)
        if "spawn_ms" in phases:
            await server.signed_in()
            logger.info(
                "Codex warm reader=%d spawn_ms=%d init_ms=%d total_ms=%d",
                uid,
                phases["spawn_ms"],
                phases["init_ms"],
                (monotonic() - started) * 1000,
            )
    except Exception as exc:
        logger.info("Codex warm reader=%d error=%s", uid, type(exc).__name__)


async def shutdown():
    servers = list(_servers.values())
    _servers.clear()
    await asyncio.gather(*(server.stop() for server in servers))
