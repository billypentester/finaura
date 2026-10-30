"""Request body size limit, enforced while the body streams in.

Multipart uploads are spooled to disk before a handler runs, so a size check
inside the handler would come too late. This middleware rejects requests
whose declared ``Content-Length`` is too large and stops reading bodies that
exceed the limit without declaring one.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from finura.core.errors import PayloadTooLargeError

# Room for multipart boundaries and form fields around the file itself.
MULTIPART_OVERHEAD = 64 * 1024


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes + MULTIPART_OVERHEAD

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers", []):
            if name == b"content-length" and value.isdigit() and int(value) > self.max_bytes:
                await _reject(send, self.max_bytes)
                return

        received = 0
        exceeded = False
        responded = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    exceeded = True
                    raise PayloadTooLargeError("the request body is too large")
            return message

        async def guarded_send(message: Message) -> None:
            # FastAPI turns any body-parsing exception into a 400; once the limit
            # was exceeded, answer 413 instead of whatever the app produced.
            nonlocal responded
            if not exceeded:
                await send(message)
            elif not responded:
                responded = True
                await _reject(send, self.max_bytes)

        await self.app(scope, limited_receive, guarded_send)


async def _reject(send: Send, limit: int) -> None:
    body = (
        b'{"error":{"code":"payload_too_large","message":"the request body exceeds '
        + str(limit).encode()
        + b' bytes","request_id":null}}'
    )
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
