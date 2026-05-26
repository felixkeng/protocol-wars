import sys
import os

# ─────────────────────────────────────────
# VENV GUARD
# Checks if we're running inside the project venv.
# If not, prints a clear message instead of a confusing ModuleNotFoundError.
# ─────────────────────────────────────────

def check_venv():
    venv_path = os.path.join(os.path.dirname(__file__), "venv")
    running_in_venv = sys.prefix == os.path.abspath(venv_path)
    if not running_in_venv:
        print("\n❌ Virtual environment not active!")
        print("\nRun this first:")
        print("   source venv/bin/activate")
        print("\nThen run:")
        print("   python main.py\n")
        sys.exit(1)

check_venv()

import asyncio
import webbrowser
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import server.logger as logger

# ─────────────────────────────────────────
# APP SETUP
# ─────────────────────────────────────────

app = FastAPI(title="Protocol Wars")

# Serve static HTML files
app.mount("/static", StaticFiles(directory="static"), name="static")


# ─────────────────────────────────────────
# PAGE ROUTES
# These just serve the HTML files.
# The HTML files themselves handle all the interactivity via JS.
# ─────────────────────────────────────────

@app.get("/")
async def control_panel():
    await logger.log("Control panel opened", protocol="SYSTEM", direction="⚡")
    return FileResponse("static/control.html")


@app.get("/log")
async def log_page():
    return FileResponse("static/log.html")


@app.get("/player/{player_id}")
async def player_page(player_id: int):
    await logger.log(
        f"Player {player_id} opened their game screen",
        protocol="SYSTEM", direction="⚡"
    )
    return FileResponse("static/player.html")


# ─────────────────────────────────────────
# LOG WEBSOCKET
# This is the WebSocket the log page connects to.
# It has nothing to do with the game — it's purely for streaming
# log messages to the browser in real time.
#
# Pattern: subscribe → dump history → stream new messages → unsubscribe on disconnect
# ─────────────────────────────────────────

@app.websocket("/ws/log")
async def log_websocket(websocket: WebSocket):
    await websocket.accept()
    queue = logger.subscribe()

    try:
        # Send all past log entries first so late-joiners see history
        for entry in logger.get_history():
            await websocket.send_json(entry)

        # Stream new entries as they arrive
        while True:
            entry = await queue.get()
            await websocket.send_json(entry)

    except WebSocketDisconnect:
        logger.unsubscribe(queue)


# ─────────────────────────────────────────
# IMPORT ROUTERS
# Each protocol registers its own routes onto this app.
# We import them here after app is defined to avoid circular imports.
# ─────────────────────────────────────────

from server.rest_routes import router as rest_router
from server.ws_routes import router as ws_router
from server.graphql_routes import graphql_router
app.include_router(rest_router)
app.include_router(ws_router)
app.include_router(graphql_router)


# ─────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────

async def open_browser():
    """Wait a moment for the server to start, then open control panel only."""
    await asyncio.sleep(1.2)
    webbrowser.open("http://localhost:8000")


if __name__ == "__main__":
    import threading

    # Start gRPC server in a background thread
    # It runs on port 50051 separately from FastAPI on 8000
    from server.grpc_handler import start_grpc_server
    grpc_server = start_grpc_server(port=50051)

    def start_browser():
        asyncio.run(open_browser())

    threading.Thread(target=start_browser, daemon=True).start()

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=False
    )