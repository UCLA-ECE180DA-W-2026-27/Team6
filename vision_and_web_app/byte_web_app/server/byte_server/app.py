"""FastAPI app: REST for commands, WebSocket for live updates.

Also serves the built web app (web/dist) so phones only need one address.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .models import (
    ActivityEvent,
    ByteStatus,
    CommandInfo,
    CommandRequest,
    CommandResult,
    EventMessage,
    RenamePerson,
    StatusMessage,
)
from .robot import RobotBackend

DEFAULT_WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"


def create_app(robot: RobotBackend, web_dist: Optional[Path] = DEFAULT_WEB_DIST) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await robot.start()
        yield
        await robot.stop()

    app = FastAPI(title="Byte API", version="0.1.0", lifespan=lifespan)

    # The app is normally served from this same server, but allow the Vite
    # dev server (or a laptop on the same network) to call the API too.
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
    )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/status", response_model=ByteStatus)
    def get_status() -> ByteStatus:
        return robot.status()

    @app.get("/api/commands", response_model=list[CommandInfo])
    def get_commands() -> list[CommandInfo]:
        return robot.commands()

    @app.post("/api/commands", response_model=CommandResult)
    async def post_command(req: CommandRequest) -> CommandResult:
        # Rejections are a normal answer ("Byte is busy"), not an HTTP error,
        # so the app can show the message.
        return await robot.send_command(req)

    @app.get("/api/events", response_model=list[ActivityEvent])
    def get_events() -> list[ActivityEvent]:
        return list(reversed(robot.events))

    @app.patch("/api/people/{person_id}", response_model=ByteStatus)
    def rename_person(person_id: str, body: RenamePerson) -> ByteStatus:
        if not robot.rename_person(person_id, body.name):
            raise HTTPException(404, "No such person")
        return robot.status()

    @app.websocket("/ws")
    async def ws(socket: WebSocket) -> None:
        await socket.accept()
        queue = robot.hub.subscribe()
        try:
            # Start every client with the full picture.
            await socket.send_text(StatusMessage(data=robot.status()).model_dump_json())
            for event in robot.events:
                await socket.send_text(EventMessage(data=event).model_dump_json())

            async def pump() -> None:
                while True:
                    await socket.send_text(await queue.get())

            async def drain() -> None:
                # We don't expect client messages; this just notices disconnects.
                while True:
                    await socket.receive_text()

            tasks = [asyncio.create_task(pump()), asyncio.create_task(drain())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            for t in done:
                exc = t.exception()
                if exc and not isinstance(exc, WebSocketDisconnect):
                    raise exc
        except WebSocketDisconnect:
            pass
        finally:
            robot.hub.unsubscribe(queue)

    if web_dist and (web_dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=web_dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            file = (web_dist / path).resolve()
            if path and file.is_file() and web_dist.resolve() in file.parents:
                return FileResponse(file)
            return FileResponse(web_dist / "index.html")

    return app
