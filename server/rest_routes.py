import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from game.engine import create_game, get_state, start_round, player_decide
import server.logger as logger

router = APIRouter(prefix="/api/rest")

WEBHOOK_URL = "http://localhost:9000/game-over"


async def _fire_webhook(game_id: str, winner: str):
    async with httpx.AsyncClient() as client:
        try:
            await client.post(WEBHOOK_URL, json={"game_id": game_id, "winner": winner}, timeout=2.0)
            await logger.log(f"Webhook fired → {WEBHOOK_URL}", protocol="REST", direction="→")
        except Exception:
            await logger.log("Webhook receiver not running — skipped", protocol="REST", level="WARN")


@router.post("/game/create")
async def api_create_game():
    await logger.log("POST /api/rest/game/create", protocol="REST", direction="→")
    state = create_game()
    response = {"game_id": state.game_id}
    await logger.log(f"Game created → {state.game_id}", protocol="ENGINE")
    await logger.log(f"200 {response}", protocol="REST", direction="←")
    return response


@router.get("/game/{game_id}/state/{player_id}")
async def api_get_state_for_player(game_id: str, player_id: int):
    await logger.log(f"GET /state for player {player_id}", protocol="REST", direction="→")
    try:
        state = get_state(game_id)
        response = state.to_dict(for_player=player_id)
        await logger.log(f"200 phase={state.phase}", protocol="REST", direction="←")
        return response
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/game/{game_id}/state")
async def api_get_state(game_id: str):
    await logger.log(f"GET /api/rest/game/{game_id[:8]}.../state", protocol="REST", direction="→")
    try:
        state = get_state(game_id)
        response = state.to_dict()
        await logger.log(f"200 phase={state.phase}", protocol="REST", direction="←")
        return response
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/game/{game_id}/round/start")
async def api_start_round(game_id: str):
    await logger.log("POST /round/start", protocol="REST", direction="→")
    try:
        state = start_round(game_id)
        await logger.log(f"Round {state.round_number} started", protocol="ENGINE")
        response = {"state": state.to_dict()}
        await logger.log(f"200 round={state.round_number}", protocol="REST", direction="←")
        return response
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class DecisionRequest(BaseModel):
    player_id: int
    decision: str


@router.post("/game/{game_id}/decide")
async def api_decide(game_id: str, body: DecisionRequest):
    await logger.log(
        f"POST /decide player={body.player_id} decision={body.decision}",
        protocol="REST", direction="→"
    )
    try:
        state = player_decide(game_id, body.player_id, body.decision)
        await logger.log(state.round_result or "Waiting for opponent", protocol="ENGINE")
        if state.winner:
            await _fire_webhook(state.game_id, state.winner)
        response = {"state": state.to_dict(for_player=body.player_id)}
        await logger.log(f"200 phase={state.phase}", protocol="REST", direction="←")
        return response
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/game/{game_id}/ready/{player_id}")
async def api_player_ready(game_id: str, player_id: int):
    from game.engine import player_ready
    await logger.log(f"POST /ready player={player_id}", protocol="REST", direction="→")
    try:
        state, both = player_ready(game_id, player_id)
        await logger.log(
            f"Player {player_id} ready. Both ready: {both}",
            protocol="ENGINE"
        )
        response = {"state": state.to_dict(for_player=player_id), "both_ready": both}
        await logger.log(f"200 both_ready={both}", protocol="REST", direction="←")
        return response
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))