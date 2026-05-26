import sys
import os

# Add proto folder to path so we can import the generated files
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'proto'))

import grpc
from concurrent import futures
import game_pb2
import game_pb2_grpc
from game.engine import create_game, start_round, player_decide, get_state, player_ready
import server.logger as logger
import asyncio

# ─────────────────────────────────────────
# GRPC SERVER IMPLEMENTATION
#
# We inherit from the GENERATED GameServiceServicer class.
# We just fill in the function bodies — the networking,
# serialization, and routing is handled by gRPC automatically.
#
# Compare to REST where we had to define routes, handle HTTP verbs,
# parse JSON, return JSON. Here we just write functions.
# ─────────────────────────────────────────

def engine_state_to_proto(state, for_player=None):
    """Convert our engine's GameState to a protobuf GameState message."""
    d = state.to_dict(for_player=for_player)
    players = [
        game_pb2.PlayerState(
            player_id=int(pid),
            score=p["score"],
            has_decided=p["has_decided"],
            card=p["card"] or ""   # proto strings can't be None
        )
        for pid, p in d["players"].items()
    ]
    return game_pb2.GameState(
        game_id=d["game_id"],
        round_number=d["round_number"],
        phase=d["phase"],
        round_result=d["round_result"] or "",
        winner=d["winner"] or "",
        players=players
    )


class GameServicer(game_pb2_grpc.GameServiceServicer):
    """
    The actual server implementation.
    Each method here corresponds to one rpc in game.proto.
    gRPC calls these methods automatically when a client calls the stub.
    """

    def CreateGame(self, request, context):
        asyncio.run(logger.log("gRPC call: CreateGame()", protocol="GRPC", direction="→"))
        state = create_game()
        asyncio.run(logger.log(f"Game created → {state.game_id}", protocol="ENGINE"))
        result = engine_state_to_proto(state)
        asyncio.run(logger.log(f"Returning GameState game_id={state.game_id}", protocol="GRPC", direction="←"))
        return result

    def StartRound(self, request, context):
        asyncio.run(logger.log(f"gRPC call: StartRound(game_id={request.game_id[:8]}...)", protocol="GRPC", direction="→"))
        try:
            state = start_round(request.game_id)
            asyncio.run(logger.log(f"Round {state.round_number} started", protocol="ENGINE"))
            result = engine_state_to_proto(state)
            asyncio.run(logger.log(f"Returning round={state.round_number}", protocol="GRPC", direction="←"))
            return result
        except ValueError as e:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(str(e))
            return game_pb2.GameState()

    def Decide(self, request, context):
        asyncio.run(logger.log(
            f"gRPC call: Decide(player={request.player_id}, decision={request.decision})",
            protocol="GRPC", direction="→"
        ))
        try:
            state = player_decide(request.game_id, request.player_id, request.decision)
            asyncio.run(logger.log(state.round_result or "Waiting for opponent", protocol="ENGINE"))
            result = engine_state_to_proto(state, for_player=request.player_id)
            asyncio.run(logger.log(f"Returning phase={state.phase}", protocol="GRPC", direction="←"))
            return result
        except ValueError as e:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details(str(e))
            return game_pb2.GameState()

    def PlayerReady(self, request, context):
        asyncio.run(logger.log(
            f"gRPC call: PlayerReady(player={request.player_id})",
            protocol="GRPC", direction="→"
        ))
        try:
            state, both = player_ready(request.game_id, request.player_id)
            asyncio.run(logger.log(f"Player {request.player_id} ready. Both: {both}", protocol="ENGINE"))
            proto_state = engine_state_to_proto(state, for_player=request.player_id)
            result = game_pb2.PlayerReadyResponse(both_ready=both, state=proto_state)
            asyncio.run(logger.log(f"Returning both_ready={both}", protocol="GRPC", direction="←"))
            return result
        except ValueError as e:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(str(e))
            return game_pb2.PlayerReadyResponse()

    def GetState(self, request, context):
        asyncio.run(logger.log(
            f"gRPC call: GetState(player={request.player_id})",
            protocol="GRPC", direction="→"
        ))
        try:
            state = get_state(request.game_id)
            result = engine_state_to_proto(state, for_player=request.player_id)
            asyncio.run(logger.log(f"Returning phase={state.phase}", protocol="GRPC", direction="←"))
            return result
        except ValueError as e:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(str(e))
            return game_pb2.GameState()


def start_grpc_server(port=50051):
    """
    Start the gRPC server on a separate port from FastAPI.
    gRPC runs on its own port because it uses HTTP/2, not HTTP/1.1.
    FastAPI (REST/WS/GraphQL) runs on 8000.
    gRPC runs on 50051 (the conventional gRPC port).
    """
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    game_pb2_grpc.add_GameServiceServicer_to_server(GameServicer(), server)
    server.add_insecure_port(f'[::]:{port}')
    server.start()
    print(f"[gRPC] Server started on port {port}")
    return server