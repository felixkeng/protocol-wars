import strawberry
from strawberry.fastapi import GraphQLRouter
from typing import Optional
from game.engine import get_state, create_game, start_round, player_decide
import server.logger as logger


# ─────────────────────────────────────────
# GRAPHQL TYPES
#
# These define the "shape" of data the client can query.
# Unlike REST where the server decides what to return,
# here the CLIENT picks which fields they want from these types.
# ─────────────────────────────────────────

@strawberry.type
class PlayerInfo:
    player_id: int
    score: int
    has_decided: bool
    card: Optional[str]  # None if hidden (opponent's card before reveal)




@strawberry.type
class GameInfo:
    game_id: str
    round_number: int
    phase: str
    round_result: Optional[str]
    winner: Optional[str]
    players: list[PlayerInfo]


@strawberry.type
class ReadyResult:
    both_ready: bool
    state: GameInfo


# ─────────────────────────────────────────
# QUERIES — read data
# The client asks for exactly what it needs.
# ─────────────────────────────────────────

@strawberry.type
class Query:

    @strawberry.field
    async def game(self, game_id: str, for_player: Optional[int] = None) -> Optional[GameInfo]:
        """
        Fetch game state. Pass for_player to get hidden-info version
        (your card visible, opponent's hidden).
        Without for_player, all cards are visible (spectator mode).
        """
        await logger.log(
            f"GraphQL query {{ game(id: {game_id[:8]}...) }}",
            protocol="GRAPHQL", direction="→"
        )
        try:
            state = get_state(game_id)
            d = state.to_dict(for_player=for_player)

            players = [
                PlayerInfo(
                    player_id=int(pid),
                    score=p["score"],
                    has_decided=p["has_decided"],
                    card=p["card"]
                )
                for pid, p in d["players"].items()
            ]

            result = GameInfo(
                game_id=d["game_id"],
                round_number=d["round_number"],
                phase=d["phase"],
                round_result=d["round_result"],
                winner=d["winner"],
                players=players
            )

            await logger.log(
                f"Returned phase={d['phase']} round={d['round_number']} to {'player '+str(for_player) if for_player else 'spectator'}",
                protocol="GRAPHQL", direction="←"
            )
            return result

        except ValueError:
            return None


# ─────────────────────────────────────────
# MUTATIONS — change data
# GraphQL separates reads (Query) from writes (Mutation).
# REST uses POST for both. GraphQL makes the intent explicit.
# ─────────────────────────────────────────

@strawberry.type
class Mutation:

    @strawberry.mutation
    async def player_ready(self, game_id: str, player_id: int) -> ReadyResult:
        from game.engine import player_ready
        await logger.log(
            f"GraphQL mutation {{ playerReady(player={player_id}) }}",
            protocol="GRAPHQL", direction="→"
        )
        state, both = player_ready(game_id, player_id)
        await logger.log(f"Player {player_id} ready. Both: {both}", protocol="ENGINE")
        d = state.to_dict(for_player=player_id)
        players = [
            PlayerInfo(player_id=int(pid), score=p["score"], has_decided=p["has_decided"], card=p["card"])
            for pid, p in d["players"].items()
        ]
        game_info = GameInfo(
            game_id=d["game_id"],
            round_number=d["round_number"],
            phase=d["phase"],
            round_result=d["round_result"],
            winner=d["winner"],
            players=players
        )
        await logger.log(f"200 both_ready={both}", protocol="GRAPHQL", direction="←")
        return ReadyResult(both_ready=both, state=game_info)

    @strawberry.mutation
    async def create_game(self) -> GameInfo:
        """Create a new game."""
        await logger.log("GraphQL mutation { createGame }", protocol="GRAPHQL", direction="→")
        state = create_game()
        await logger.log(f"Game created → {state.game_id}", protocol="ENGINE")
        d = state.to_dict()
        players = [
            PlayerInfo(player_id=int(pid), score=p["score"], has_decided=p["has_decided"], card=p["card"])
            for pid, p in d["players"].items()
        ]
        result = GameInfo(
            game_id=d["game_id"],
            round_number=d["round_number"],
            phase=d["phase"],
            round_result=d["round_result"],
            winner=d["winner"],
            players=players
        )
        await logger.log(f"200 game_id={state.game_id}", protocol="GRAPHQL", direction="←")
        return result

    @strawberry.mutation
    async def start_round(self, game_id: str) -> GameInfo:
        """Start a new round — deals cards to both players."""
        await logger.log("GraphQL mutation { startRound }", protocol="GRAPHQL", direction="→")
        state = start_round(game_id)
        await logger.log(f"Round {state.round_number} started", protocol="ENGINE")
        d = state.to_dict()
        players = [
            PlayerInfo(player_id=int(pid), score=p["score"], has_decided=p["has_decided"], card=p["card"])
            for pid, p in d["players"].items()
        ]
        result = GameInfo(
            game_id=d["game_id"],
            round_number=d["round_number"],
            phase=d["phase"],
            round_result=d["round_result"],
            winner=d["winner"],
            players=players
        )
        await logger.log(f"200 round={state.round_number}", protocol="GRAPHQL", direction="←")
        return result

    @strawberry.mutation
    async def decide(self, game_id: str, player_id: int, decision: str) -> GameInfo:
        """
        Submit hold or swap decision for a player.
        Notice: same action as REST POST /decide, but the intent is
        explicit in the mutation name, and the client chooses
        exactly which fields to get back.
        """
        await logger.log(
            f"GraphQL mutation {{ decide(player={player_id}, decision={decision}) }}",
            protocol="GRAPHQL", direction="→"
        )
        state = player_decide(game_id, player_id, decision)
        await logger.log(state.round_result or "Waiting for opponent", protocol="ENGINE")
        d = state.to_dict(for_player=player_id)
        players = [
            PlayerInfo(player_id=int(pid), score=p["score"], has_decided=p["has_decided"], card=p["card"])
            for pid, p in d["players"].items()
        ]
        result = GameInfo(
            game_id=d["game_id"],
            round_number=d["round_number"],
            phase=d["phase"],
            round_result=d["round_result"],
            winner=d["winner"],
            players=players
        )
        await logger.log(f"200 phase={state.phase}", protocol="GRAPHQL", direction="←")
        return result


# ─────────────────────────────────────────
# SCHEMA + ROUTER
# Strawberry generates the schema from the types above.
# Mount this on FastAPI just like a REST router.
# ─────────────────────────────────────────

schema = strawberry.Schema(query=Query, mutation=Mutation)
graphql_router = GraphQLRouter(schema, path="/graphql")