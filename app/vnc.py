"""noVNC: serve the viewer and proxy its WebSocket to the local websockify.

One published port is easier to reason about (and to put behind authentik) than
exposing 6080 as well.
"""
from __future__ import annotations

import asyncio
import logging
import os

import websockets
from fastapi import WebSocket, WebSocketDisconnect

log = logging.getLogger("ea.vnc")

NOVNC_DIR = os.environ.get("NOVNC_DIR", "/usr/share/novnc")
WS_TARGET = os.environ.get("VNC_WS_TARGET", "ws://127.0.0.1:6080/")


async def websocket_proxy(websocket: WebSocket) -> None:
    protocols = websocket.scope.get("subprotocols") or []
    await websocket.accept(subprotocol=protocols[0] if protocols else None)
    try:
        async with websockets.connect(
            WS_TARGET,
            subprotocols=protocols or None,
            max_size=None,
            ping_interval=None,
            open_timeout=10,
        ) as upstream:

            async def client_to_upstream() -> None:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    if message.get("bytes") is not None:
                        await upstream.send(message["bytes"])
                    elif message.get("text") is not None:
                        await upstream.send(message["text"])

            async def upstream_to_client() -> None:
                async for data in upstream:
                    if isinstance(data, bytes):
                        await websocket.send_bytes(data)
                    else:
                        await websocket.send_text(data)

            tasks = [asyncio.create_task(client_to_upstream()),
                     asyncio.create_task(upstream_to_client())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                try:
                    task.result()
                except Exception:  # noqa: BLE001 - a closed socket is normal
                    pass
    except WebSocketDisconnect:
        return
    except Exception as exc:  # noqa: BLE001
        log.info("vnc proxy closed: %s", exc)
    finally:
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass
