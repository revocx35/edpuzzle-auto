import asyncio
import websockets


async def main():
    async with websockets.connect("ws://127.0.0.1:8080/vnc/websockify",
                                  subprotocols=["binary"], max_size=None,
                                  open_timeout=8) as ws:
        data = await asyncio.wait_for(ws.recv(), 8)
        raw = data if isinstance(data, (bytes, bytearray)) else str(data).encode()
        print("subprotocol:", ws.subprotocol)
        print("first bytes:", bytes(raw)[:16])
        print("ok:", bytes(raw).startswith(b"RFB"))


asyncio.run(main())
