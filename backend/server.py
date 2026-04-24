"""
Нарды — WebSocket-сервер для 2 игроков
Поддерживает: создание комнат, присоединение, синхронизацию игрового состояния
"""
import asyncio
import json
import random
import string
import time
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import uvicorn

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Хранилище комнат: {room_id: RoomState}
rooms: dict = {}


def gen_room_id():
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))


class RoomState:
    def __init__(self, room_id: str, player1_id: str, player1_name: str):
        self.room_id = room_id
        self.players = {0: {"id": player1_id, "name": player1_name, "ws": None}}
        self.game_state = None
        self.created_at = time.time()
        self.started = False

    def add_player2(self, player_id: str, player_name: str):
        self.players[1] = {"id": player_id, "name": player_name, "ws": None}

    def is_full(self):
        return len(self.players) == 2

    async def broadcast(self, message: dict, exclude_player: int = None):
        for idx, player in self.players.items():
            if idx == exclude_player:
                continue
            ws = player.get("ws")
            if ws:
                try:
                    await ws.send_text(json.dumps(message))
                except Exception:
                    pass

    async def send_to(self, player_idx: int, message: dict):
        player = self.players.get(player_idx)
        if player and player.get("ws"):
            try:
                await player["ws"].send_text(json.dumps(message))
            except Exception:
                pass


# ── REST API ──────────────────────────────────────────────────────────────────

@app.post("/create_room")
async def create_room(body: dict):
    """Создать комнату. Вызывается после успешной оплаты Stars."""
    player_id = body.get("player_id", str(random.randint(1000, 9999)))
    player_name = body.get("player_name", "Игрок 1")

    room_id = gen_room_id()
    while room_id in rooms:
        room_id = gen_room_id()

    rooms[room_id] = RoomState(room_id, player_id, player_name)
    return {"room_id": room_id, "player_idx": 0}


@app.post("/join_room")
async def join_room(body: dict):
    """Присоединиться к комнате."""
    room_id = body.get("room_id", "").upper()
    player_id = body.get("player_id", str(random.randint(1000, 9999)))
    player_name = body.get("player_name", "Игрок 2")

    room = rooms.get(room_id)
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена")
    if room.is_full():
        raise HTTPException(status_code=409, detail="Комната заполнена")

    room.add_player2(player_id, player_name)
    return {"room_id": room_id, "player_idx": 1}


@app.get("/room_status/{room_id}")
async def room_status(room_id: str):
    room = rooms.get(room_id.upper())
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена")
    return {
        "room_id": room.room_id,
        "players": {str(k): {"name": v["name"]} for k, v in room.players.items()},
        "full": room.is_full(),
        "started": room.started,
    }


# ── WEBSOCKET ─────────────────────────────────────────────────────────────────

@app.websocket("/ws/{room_id}/{player_idx}")
async def websocket_endpoint(websocket: WebSocket, room_id: str, player_idx: int):
    room = rooms.get(room_id.upper())
    if not room:
        await websocket.close(code=4004, reason="Room not found")
        return

    player = room.players.get(player_idx)
    if not player:
        await websocket.close(code=4003, reason="Player slot not found")
        return

    await websocket.accept()
    player["ws"] = websocket

    # Уведомляем обоих игроков о текущем составе
    await room.broadcast({
        "type": "player_joined",
        "player_idx": player_idx,
        "player_name": player["name"],
        "players": {str(k): v["name"] for k, v in room.players.items()},
        "full": room.is_full(),
    })

    # Если комната заполнена — стартуем
    if room.is_full() and not room.started:
        room.started = True
        await room.broadcast({
            "type": "game_start",
            "players": {
                "0": room.players[0]["name"],
                "1": room.players[1]["name"],
            }
        })

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            msg_type = msg.get("type")

            if msg_type == "game_state":
                # Один из игроков отправляет обновлённое состояние игры
                room.game_state = msg.get("state")
                await room.broadcast(msg, exclude_player=player_idx)

            elif msg_type == "move":
                # Ход: пересылаем второму игроку
                await room.broadcast(msg, exclude_player=player_idx)

            elif msg_type == "ping":
                await websocket.send_text(json.dumps({"type": "pong"}))

            elif msg_type == "chat":
                await room.broadcast({
                    "type": "chat",
                    "from": player["name"],
                    "text": msg.get("text", "")
                })

    except WebSocketDisconnect:
        player["ws"] = None
        await room.broadcast({
            "type": "player_disconnected",
            "player_idx": player_idx,
            "player_name": player["name"],
        })


# ── STATIC FILES (фронтенд) ───────────────────────────────────────────────────
import os
frontend_path = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.exists(frontend_path):
    app.mount("/", StaticFiles(directory=frontend_path, html=True), name="frontend")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
