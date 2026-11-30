import asyncio
import websockets


async def probe(path):
    try:
        async with websockets.connect("ws://127.0.0.1:8080" + path,
                                      subprotocols=["binary"], max_size=None,
                                      open_timeout=8) as ws:
            data = await asyncio.wait_for(ws.recv(), 8)
            raw = bytes(data) if isinstance(data, (bytes, bytearray)) else str(data).encode()
            return raw.startswith(b"RFB")
    except Exception as exc:  # noqa: BLE001
        return f"ERR {type(exc).__name__}: {exc}"


async def main():
    for path in ("/vnc/websockify", "/vnc/vnc/websockify", "/vnc/any/other"):
        print(path, "->", await asyncio.run(probe(path)) if False else await probe(path))


asyncio.run(main())
