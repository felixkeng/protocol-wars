import random
import uuid
from dataclasses import dataclass, field
from typing import Optional

# ─────────────────────────────────────────
# CARD DEFINITIONS
# ─────────────────────────────────────────

SUITS = ["♠", "♥", "♦", "♣"]
RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
RANK_VALUES = {r: i for i, r in enumerate(RANKS)}  # 2=0, A=12

def make_deck() -> list[str]:
    deck = [f"{rank}{suit}" for suit in SUITS for rank in RANKS]
    random.shuffle(deck)
    return deck

def random_card() -> str:
    return f"{random.choice(RANKS)}{random.choice(SUITS)}"

def card_value(card: str) -> int:
    rank = card[:-1]
    return RANK_VALUES[rank]


# ─────────────────────────────────────────
# PLAYER STATE
# ─────────────────────────────────────────

@dataclass
class PlayerState:
    player_id: int
    score: int = 0
    current_card: Optional[str] = None
    has_decided: bool = False
    decision: Optional[str] = None      # "hold" or "swap"
    has_swapped: bool = False            # can only swap once per round


# ─────────────────────────────────────────
# GAME STATE
# ─────────────────────────────────────────

@dataclass
class GameState:
    
    game_id: str
    players: dict[int, PlayerState] = field(default_factory=dict)
    round_number: int = 0
    round_result: Optional[str] = None
    winner: Optional[str] = None
    phase: str = "waiting"   # waiting → deciding → reveal → done

    WIN_SCORE: int = 5
    ready_for_next: set = field(default_factory=set)

    def to_dict(self, for_player: Optional[int] = None) -> dict:
        """
        Convert state to dict.
        IMPORTANT: each player only sees their OWN card, not the opponent's.
        This is hidden information — a key game mechanic.
        The opponent's card is revealed only after both decide.
        """
        players_out = {}
        for pid, p in self.players.items():
            is_me = (pid == for_player)
            players_out[str(pid)] = {
                "score": p.score,
                "has_decided": p.has_decided,
                # Only show card if: it's your own card, OR round is in reveal phase
                "card": p.current_card if (is_me or self.phase == "reveal") else None,
            }

        return {
            "game_id": self.game_id,
            "round_number": self.round_number,
            "phase": self.phase,
            "players": players_out,
            "round_result": self.round_result,
            "winner": self.winner,
        }

    def both_decided(self) -> bool:
        return all(p.has_decided for p in self.players.values())


# ─────────────────────────────────────────
# IN-MEMORY GAME STORE
# ─────────────────────────────────────────

games: dict[str, GameState] = {}


# ─────────────────────────────────────────
# GAME ACTIONS
# ─────────────────────────────────────────

def create_game() -> GameState:
    state = GameState(
        game_id=str(uuid.uuid4()),
        players={
            1: PlayerState(player_id=1),
            2: PlayerState(player_id=2),
        }
    )
    games[state.game_id] = state
    print(f"[Engine] Game created: {state.game_id}")
    return state


def start_round(game_id: str) -> GameState:
    """
    Deal each player a new card and reset decisions.
    Called at the start of each round.
    """
    state = games.get(game_id)
    if not state:
        raise ValueError(f"Game {game_id} not found.")

    state.round_number += 1
    state.round_result = None
    state.phase = "deciding"

    for p in state.players.values():
        p.current_card = random_card()
        p.has_decided = False
        p.decision = None
        p.has_swapped = False

    return state


def player_decide(game_id: str, player_id: int, decision: str) -> GameState:
    """
    Record a player's decision for this round: "hold" or "swap".
    If swapping, deal them a new card immediately.
    If both players have decided, resolve the round automatically.
    """
    state = games.get(game_id)
    if not state:
        raise ValueError(f"Game {game_id} not found.")
    if state.phase != "deciding":
        raise ValueError("Not in decision phase.")

    player = state.players.get(player_id)
    if not player:
        raise ValueError(f"Player {player_id} not found.")
    if player.has_decided:
        raise ValueError("You already made your decision this round.")
    if decision not in ("hold", "swap"):
        raise ValueError("Decision must be 'hold' or 'swap'.")
    if decision == "swap" and player.has_swapped:
        raise ValueError("You already swapped this round.")

    player.decision = decision
    player.has_decided = True

    if decision == "swap":
        old_card = player.current_card
        player.current_card = random_card()
        player.has_swapped = True

    # If both players decided, resolve the round
    if state.both_decided():
        _resolve_round(state)

    return state


def _resolve_round(state: GameState):
    """Compare cards and award point to winner. Called internally."""
    p1 = state.players[1]
    p2 = state.players[2]

    v1 = card_value(p1.current_card)
    v2 = card_value(p2.current_card)

    state.phase = "reveal"

    if v1 > v2:
        p1.score += 1
        state.round_result = (
            f"Round {state.round_number}: "
            f"P1 {p1.current_card} ({p1.decision}) vs "
            f"P2 {p2.current_card} ({p2.decision}) → Player 1 wins the round!"
        )
    elif v2 > v1:
        p2.score += 1
        state.round_result = (
            f"Round {state.round_number}: "
            f"P1 {p1.current_card} ({p1.decision}) vs "
            f"P2 {p2.current_card} ({p2.decision}) → Player 2 wins the round!"
        )
    else:
        state.round_result = (
            f"Round {state.round_number}: "
            f"P1 {p1.current_card} ({p1.decision}) vs "
            f"P2 {p2.current_card} ({p2.decision}) → TIE! No point awarded."
        )

    # Check if game is over
    if p1.score >= state.WIN_SCORE:
        state.winner = "player1"
        state.phase = "done"
        state.round_result += " — GAME OVER! Player 1 wins!"
    elif p2.score >= state.WIN_SCORE:
        state.winner = "player2"
        state.phase = "done"
        state.round_result += " — GAME OVER! Player 2 wins!"


def get_state(game_id: str) -> GameState:
    state = games.get(game_id)
    if not state:
        raise ValueError(f"Game {game_id} not found.")
    return state


def is_game_over(game_id: str) -> bool:
    return get_state(game_id).winner is not None

def player_ready(game_id: str, player_id: int) -> tuple[GameState, bool]:
    """
    Mark a player as ready for the next round.
    Returns (state, both_ready).
    Only starts the round when BOTH players are ready.
    """
    state = games.get(game_id)
    if not state:
        raise ValueError(f"Game {game_id} not found.")
    state.ready_for_next.add(player_id)
    both = len(state.ready_for_next) >= 2
    if both:
        state.ready_for_next = set()
        start_round(game_id)
    return state, both