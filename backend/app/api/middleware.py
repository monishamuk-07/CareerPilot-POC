"""Request body limits for uploads and JSON endpoints that accept long text.

FastAPI parses multipart bodies (spooling files to disk) before the endpoint
runs, so the size limit has to be enforced earlier, at the ASGI layer:

* a declared ``Content-Length`` above the limit is rejected before the
  application sees the request, and
* the bytes actually received are counted, so a missing or false
  ``Content-Length`` cannot be used to stream an unbounded body.

Before answering 413, the rest of the body is read and discarded (never
stored) up to a bounded amount. Replying while a client or reverse proxy is
still sending makes the connection reset, and proxies such as the Next.js
rewrite then report a 500 instead of the 413.
"""

import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Multipart framing (boundaries, part headers) on top of the file itself.
MULTIPART_OVERHEAD_BYTES = 64 * 1024
# Discard at most this many extra bytes to deliver a clean 413; beyond it, just close.
DRAIN_FACTOR = 4


class _BodyTooLarge(Exception):
    pass


class UploadSizeLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        path: str | None = None,
        path_prefix: str | None = None,
        methods: tuple[str, ...] = ("POST",),
        max_file_bytes: int,
        too_large_message: str | None = None,
    ) -> None:
        """Limit ``methods`` requests to ``path`` exactly, or to every path under ``path_prefix``."""
        if (path is None) == (path_prefix is None):
            raise ValueError("Give exactly one of path and path_prefix")
        self.app = app
        self.path = path
        self.path_prefix = path_prefix.rstrip("/") if path_prefix else None
        self.methods = frozenset(methods)
        self.max_file_bytes = max_file_bytes
        self.custom_message = too_large_message
        self.max_body = max_file_bytes + MULTIPART_OVERHEAD_BYTES
        self.max_drain = self.max_body * DRAIN_FACTOR

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in self.methods or not self._applies(scope["path"]):
            await self.app(scope, receive, send)
            return

        for name, value in scope["headers"]:
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    await self._reject(send, 400, "Invalid Content-Length header", close=True)
                    return
                if declared > self.max_body:
                    drained = declared <= self.max_drain and await self._drain(receive, 0)
                    await self._reject(send, 413, self._too_large_message(), close=not drained)
                    return

        received = 0
        too_large = False
        body_complete = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received, too_large, body_complete
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body:
                    too_large = True
                    body_complete = not message.get("more_body", False)
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal response_started
            # The body parser turns our exception into its own 400 error; suppress that
            # response so the client gets the accurate 413 below.
            if too_large:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLarge:
            pass
        if too_large and not response_started:
            drained = body_complete or await self._drain(receive, received)
            await self._reject(send, 413, self._too_large_message(), close=not drained)

    def _applies(self, path: str) -> bool:
        if self.path is not None:
            return path == self.path
        assert self.path_prefix is not None
        return path == self.path_prefix or path.startswith(f"{self.path_prefix}/")

    async def _drain(self, receive: Receive, already: int) -> bool:
        """Read and discard the remaining body. False if it exceeded the drain cap."""
        total = already
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return False
            total += len(message.get("body", b""))
            if total > self.max_drain:
                return False
            if not message.get("more_body", False):
                return True

    def _too_large_message(self) -> str:
        if self.custom_message:
            return self.custom_message
        return f"The file is larger than the {max(1, self.max_file_bytes // (1024 * 1024))} MB limit."

    @staticmethod
    async def _reject(send: Send, status: int, detail: str, *, close: bool) -> None:
        body = json.dumps({"detail": detail}).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ]
        if close:
            headers.append((b"connection", b"close"))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
