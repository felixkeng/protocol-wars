from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from game.engine import create_game, start_round, player_decide, get_state
import server.logger as logger

router = APIRouter()

# ─────────────────────────────────────────
# WEBSOCKET GAME SERVER — Higher or Lower
#
# Key WebSocket concepts demonstrated here:
# - Server waits for BOTH players independently before resolving
# - Hidden information: each player only sees their own card
# - Server pushes different state to each player (not broadcast blindly)
# - True bidirectional — both players send decisions simultaneously
# ─────────────────────────────────────────

# game_id → {player_id: websocket}
game_rooms: dict[str, dict[int, WebSocket]] = {}


async def push_state(game_id: str):
    """
    Push state to each player individually.
    Each player gets a version of state with only THEIR card visible.
    This is hidden information — opponent's card is masked until reveal.
    """
    room = game_rooms.get(game_id, {})
    state = get_state(game_id)
    for player_id, ws in room.items():
        try:
            await ws.send_json({
                "type": "state",
                "state": state.to_dict(for_player=player_id)
            })
        except Exception:
            pass


async def broadcast(game_id: str, message: dict):
    """Push identical message to all players."""
    room = game_rooms.get(game_id, {})
    for ws in room.values():
        try:
            await ws.send_json(message)
        except Exception:
            pass


async def send_to(game_id: str, player_id: int, message: dict):
    """Send to one specific player."""
    ws = game_rooms.get(game_id, {}).get(player_id)
    if ws:
        try:
            await ws.send_json(message)
        except Exception:
            pass


@router.websocket("/ws/game/{game_id}/{player_id}")
async def game_websocket(websocket: WebSocket, game_id: str, player_id: int):
    await websocket.accept()

    await logger.log(
        f"Player {player_id} connected to game {game_id[:8]}...",
        protocol="WS", direction="⚡"
    )

    # Register player
    if game_id not in game_rooms:
        game_rooms[game_id] = {}
    game_rooms[game_id][player_id] = websocket

    # Send current state
    try:
        state = get_state(game_id)
        await websocket.send_json({
            "type": "state",
            "state": state.to_dict(for_player=player_id)
        })
    except ValueError:
        await websocket.send_json({"type": "error", "message": "Game not found"})
        return

    room = game_rooms[game_id]

    # Notify room of connection
    await broadcast(game_id, {
        "type": "room",
        "connected": list(room.keys()),
        "message": f"Player {player_id} joined. {len(room)}/2 players connected."
    })

    # Start first round when both connect
    if len(room) == 2:
        await logger.log("Both players connected — starting round 1", protocol="WS", direction="⚡")
        state = start_round(game_id)
        await logger.log(f"Round {state.round_number} started — cards dealt", protocol="ENGINE")
        await broadcast(game_id, {
            "type": "round_start",
            "round": state.round_number,
            "message": "Cards dealt! Choose: hold or swap?"
        })
        # Push state individually so each player only sees their own card
        await push_state(game_id)

    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action")

            # ── DECISION: hold or swap ────────────────
            if action in ("hold", "swap"):
                await logger.log(
                    f"Player {player_id} chose: {action}",
                    protocol="WS", direction="→"
                )

                try:
                    state = player_decide(game_id, player_id, action)

                    # Tell this player their decision was recorded
                    await send_to(game_id, player_id, {
                        "type": "decision_ack",
                        "message": f"You chose to {action}. Waiting for opponent...",
                        "state": state.to_dict(for_player=player_id)
                    })

                    # Tell opponent someone decided (but not what)
                    opponent_id = 2 if player_id == 1 else 1
                    await send_to(game_id, opponent_id, {
                        "type": "opponent_decided",
                        "message": "Opponent has made their choice. Waiting for you..."
                    })

                    await logger.log(
                        f"Player {player_id} decided. Both decided: {state.both_decided()}",
                        protocol="ENGINE"
                    )

                    # If both decided, round is resolved — push full reveal to everyone
                    if state.phase == "reveal" or state.phase == "done":
                        await logger.log(state.round_result, protocol="ENGINE")
                        await logger.log(
                            "Both decided — pushing reveal to all players",
                            protocol="WS", direction="←"
                        )

                        # Now both cards are visible (phase=reveal)
                        await broadcast(game_id, {
                            "type": "round_result",
                            "result": state.round_result,
                            "state": state.to_dict()  # no for_player = both cards visible
                        })

                        if state.winner:
                            await logger.log(f"🏆 {state.winner} wins the game!", protocol="ENGINE")
                            await broadcast(game_id, {
                                "type": "game_over",
                                "winner": state.winner,
                                "rounds": state.round_number
                            })
                        else:
                            # Start next round after short delay signal
                            await broadcast(game_id, {
                                "type": "next_round_ready",
                                "message": "Click Ready to start next round."
                            })

                except ValueError as e:
                    await send_to(game_id, player_id, {
                        "type": "error", "message": str(e)
                    })

            # ── READY FOR NEXT ROUND ──────────────────
            elif action == "ready":
                state = get_state(game_id)

                # Track who is ready
                if not hasattr(state, '_ready'):
                    state._ready = set()
                state._ready.add(player_id)

                await logger.log(f"Player {player_id} ready for next round", protocol="WS")

                if len(state._ready) == 2:
                    state._ready = set()
                    state = start_round(game_id)
                    await logger.log(
                        f"Round {state.round_number} started — cards dealt",
                        protocol="ENGINE"
                    )
                    await broadcast(game_id, {
                        "type": "round_start",
                        "round": state.round_number,
                        "message": "New cards dealt! Choose: hold or swap?"
                    })
                    await push_state(game_id)
                else:
                    await send_to(game_id, player_id, {
                        "type": "waiting_ready",
                        "message": "Waiting for opponent to ready up..."
                    })

    except WebSocketDisconnect:
        await logger.log(
            f"Player {player_id} disconnected from {game_id[:8]}...",
            protocol="WS", direction="⚡"
        )
        room.pop(player_id, None)
        await broadcast(game_id, {
            "type": "room",
            "connected": list(room.keys()),
            "message": f"Player {player_id} disconnected."
        })