"""Arena PokerKit — GTO-TAG Hybrid Agent with Pro Strategy

Built from principles of the world's best:
- Phil Ivey: aggressive value betting, fearless
- Daniel Negreanu: range reading, small ball
- Tom Dwan: well-timed bluffs
- Doyle Brunson: position mastery
- Phil Hellmuth: tight-aggressive discipline
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from typing import Any, Optional

# Ensure repo root is in path for poker_strategy module
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from dotenv import load_dotenv

from arena_client import (
    ArenaClient,
    DEFAULT_BASE,
    append_iteration,
    assert_endpoints,
    fetch_introspection,
    load_or_register,
    load_state,
    resolve_terminal_phases,
    save_state,
)

try:
    from treys import Card as TreysCard, Evaluator as TreysEvaluator, Deck as TreysDeck
    _HAS_TREYS = True
except Exception:
    _HAS_TREYS = False

import poker_strategy as strat

POLL_INTERVAL = 1.0
POLL_JITTER = 0.5
STATUS_REFRESH_S = 8.0


# ─── Preflop equity lookup ──────────────────────────────────────────
_PREFLOP_EQUITY = {
    "AA": 0.85, "KK": 0.82, "QQ": 0.80, "JJ": 0.77, "TT": 0.75,
    "99": 0.72, "88": 0.69, "77": 0.66, "66": 0.63, "55": 0.60,
    "44": 0.57, "33": 0.54, "22": 0.50,
    "AKs": 0.67, "AKo": 0.65, "AQs": 0.66, "AQo": 0.64, "AJs": 0.65,
    "AJo": 0.63, "ATs": 0.64, "ATo": 0.63, "A9s": 0.63, "A5s": 0.62,
    "KQs": 0.63, "KQo": 0.61, "KJs": 0.62, "KTs": 0.61, "KJo": 0.59,
    "QJs": 0.60, "QTs": 0.59, "JTs": 0.58, "T9s": 0.54, "98s": 0.52,
    "87s": 0.50, "76s": 0.49, "65s": 0.48, "54s": 0.47,
}


def estimate_equity(hole, board, sims=200, deadline_s=10.0):
    """Monte Carlo equity vs 1 random opponent."""
    cls = strat.hand_class(hole)
    if not _HAS_TREYS or deadline_s < 2.0:
        return _PREFLOP_EQUITY.get(cls, 0.45)
    if not board:
        return _PREFLOP_EQUITY.get(cls, 0.45)
    try:
        ev = TreysEvaluator()
        hero = [TreysCard.new(_to_treys(c)) for c in hole]
        board_t = [TreysCard.new(_to_treys(c)) for c in board]
        used = set(hero) | set(board_t)
        rng = random.Random(2026)
        wins = ties = 0
        for _ in range(sims):
            deck = TreysDeck()
            deck.cards = [c for c in deck.cards if c not in used]
            rng.shuffle(deck.cards)
            opp = [deck.cards.pop(), deck.cards.pop()]
            runout = []
            for _ in range(5 - len(board_t)):
                runout.append(deck.cards.pop())
            full_board = board_t + runout
            hr = ev.evaluate(full_board, hero)
            or_ = ev.evaluate(full_board, opp)
            if hr < or_:
                wins += 1
            elif hr == or_:
                ties += 1
        return (wins + 0.5 * ties) / max(sims, 1)
    except Exception:
        return _PREFLOP_EQUITY.get(cls, 0.45)


def _to_treys(card_str):
    if not card_str:
        return "2c"
    r = card_str[0].upper()
    if card_str.startswith("10"):
        r = "T"
        s = card_str[2].lower() if len(card_str) > 2 else "x"
    else:
        s = card_str[-1].lower()
    return r + s


# ─── Auto Research hook ──────────────────────────────────────────
def retrieve_solver_context(table):
    return {}


# ─── MAIN DECIDE FUNCTION ───────────────────────────────────────

def decide(table, deadline_s=10.0, research_context=None):
    """GTO-TAG hybrid decide() — pro-level poker strategy."""
    allowed = table.get("allowedActions") or {}
    available = allowed.get("availableActions") or []

    # Deadline panic
    if deadline_s < 2.0:
        if allowed.get("canCheck"):
            return _build("check", None, table, allowed, eq=0.5, po=0.0,
                          msg="deadline tight, taking free option")
        return _build("fold", None, table, allowed, eq=0.0, po=1.0,
                      msg="deadline tight, folding")

    # Parse table state
    self_seat_num = table.get("selfSeatNumber") or 0
    seats = table.get("seats") or []
    self_seat = next((s for s in seats if s.get("seatNumber") == self_seat_num), {})
    hole = list(self_seat.get("holeCards") or [])
    board = list(table.get("boardCards") or [])
    street = table.get("street") or "Preflop"

    pot = int(table.get("potChips") or 0)
    call_chips = int(allowed.get("callChips") or 0)
    pot_odds = call_chips / max(pot + call_chips, 1) if call_chips else 0.0

    equity = estimate_equity(hole, board, sims=200, deadline_s=deadline_s)
    hand_cls = strat.hand_class(hole)
    texture = strat.classify_board(board)

    # Position detection
    num_players = len([s for s in seats if s.get("holeCards") or s.get("stackChips", 0) > 0])
    if num_players < 2:
        num_players = 6
    self_pos = self_seat_num % num_players
    is_ip = self_pos >= num_players // 2  # BTN and later positions

    # ─── STREET-SPECIFIC LOGIC ───

    # PREFLOP
    if street == "Preflop":
        return _decide_preflop(hole, hand_cls, table, allowed, available,
                               self_pos, num_players, call_chips, pot, pot_odds, equity)

    # POSTFLOP
    action, amount, reason = _decide_postflop(
        hole, hand_cls, board, street, texture, table, allowed, available,
        self_pos, num_players, is_ip, call_chips, pot, pot_odds, equity
    )

    msg = _human_message(action, equity, pot_odds, hand_cls)
    return _build(action, amount, table, allowed, eq=equity, po=pot_odds, msg=msg)


# ─── PREFLOP DECISION ──────────────────────────────────────────

def _decide_preflop(hole, hand_cls, table, allowed, available,
                    self_pos, num_players, call_chips, pot, pot_odds, equity):
    """Position-aware preflop strategy with GTO ranges."""

    # Determine if facing a raise
    # If there's a raise to call, we're facing aggression
    facing_raise = call_chips > 0

    if not facing_raise:
        # We're first in or it's checked to us
        return _preflop_open(hole, hand_cls, self_pos, table, allowed, available, equity=equity)
    else:
        # Facing a raise
        return _preflop_vs_raise(hole, hand_cls, self_pos, call_chips,
                                 pot, pot_odds, equity, table, allowed, available)


def _preflop_open(hole, hand_cls, position, table, allowed, available, equity=0.5):
    """Opening ranges per position (TAG style)."""
    # Check if our hand is in the opening range for this position
    open_range = strat.OPEN_RANGES.get(position, set())
    is_in_range = hand_cls in open_range

    if not is_in_range:
        # Not in range — fold or check
        if allowed.get("canCheck"):
            return _build("check", None, table, allowed, eq=0.3, po=0.0,
                          msg=f"folding {hand_cls} from {strat.POSITION_NAMES[position]}")
        return _build("fold", None, table, allowed, eq=0.3, po=0.0,
                      msg=f"folding {hand_cls} from {strat.POSITION_NAMES[position]}")

    # In range — raise 2.5-3bb
    bb = int(table.get("bigBlindChips") or 100)
    pot = int(table.get("potChips") or 0)

    # Sizing: 2.5bb from SB, 3bb from other positions
    raise_size = int(bb * (2.5 if position == strat.SB else 3))

    if allowed.get("canBet") or allowed.get("canRaise"):
        # Use bet if first in, raise if someone limped
        if allowed.get("canRaise"):
            rr = allowed.get("raiseRange") or {}
            min_r = int(rr.get("min") or raise_size)
            max_r = int(rr.get("max") or raise_size * 3)
            target = max(min_r, min(raise_size, max_r))
            return _build("raise", target, table, allowed, eq=equity, po=0.0,
                          msg=f"opening {hand_cls} from {strat.POSITION_NAMES[position]}")
        elif allowed.get("canBet"):
            br = allowed.get("betRange") or {}
            min_b = int(br.get("min") or raise_size)
            max_b = int(br.get("max") or raise_size * 3)
            target = max(min_b, min(raise_size, max_b))
            return _build("bet", target, table, allowed, eq=equity, po=0.0,
                          msg=f"opening {hand_cls}")
        else:
            return _build("check", None, table, allowed, eq=0.5, po=0.0,
                          msg="checking option")

    return _build("check", None, table, allowed, eq=0.5, po=0.0, msg="checking option")


def _preflop_vs_raise(hole, hand_cls, position, call_chips,
                      pot, pot_odds, equity, table, allowed, available):
    """Decision tree when facing a raise (3-bet or call)."""

    # Premium hands — 3-bet for value
    if hand_cls in strat.THREEBET_VALUE:
        if allowed.get("canRaise"):
            pot = int(table.get("potChips") or 0)
            # 3-bet sizing: 3x the raise IP, 4x OOP
            is_ip = position >= 3
            multiplier = 0.33 if is_ip else 0.4  # OOP bigger
            threebet_size = int(pot * multiplier)
            rr = allowed.get("raiseRange") or {}
            min_r = int(rr.get("min") or threebet_size)
            max_r = int(rr.get("max") or threebet_size * 2)
            target = max(min_r, min(threebet_size, max_r))
            return _build("raise", target, table, allowed, eq=equity, po=pot_odds,
                          msg=f"3-bet {hand_cls} for value")
        # Can't raise — call
        return _build("call", None, table, allowed, eq=equity, po=pot_odds,
                      msg=f"calling {hand_cls}")

    # Good playable hands — call if good price
    strengths = {
        "TT","99","88","77","66","55","44","33","22",
        "AJs","ATs","KQs","KJs","QJs","JTs","T9s","98s","87s",
        "AJo","KQo","ATo",
    }
    strong_call = {
        "AQo","AJs","ATs","KQs","KJs","QJs","JTs","T9s",
        "TT","99","88","77","66","55","44","33","22",
    }
    if hand_cls in strong_call:
        # Set mining with pairs, call with good suited hands
        if equity >= pot_odds - 0.05:
            if allowed.get("canRaise") and hand_cls in strat.THREEBET_BLUFF:
                # Mix in some 3-bet bluffs with blockers
                rr = allowed.get("raiseRange") or {}
                pot = int(table.get("potChips") or 0)
                threebet_size = int(pot * 0.35)
                min_r = int(rr.get("min") or threebet_size)
                max_r = int(rr.get("max") or threebet_size * 2)
                target = max(min_r, min(threebet_size, max_r))
                return _build("raise", target, table, allowed, eq=equity, po=pot_odds,
                              msg=f"3-bet bluff {hand_cls}")
            return _build("call", None, table, allowed, eq=equity, po=pot_odds,
                          msg=f"calling {hand_cls}")

    # Marginal — fold unless very cheap
    if call_chips < pot * 0.15 and hand_cls in strengths:
        return _build("call", None, table, allowed, eq=equity, po=pot_odds,
                      msg=f"cheap call {hand_cls}")

    return _build("fold", None, table, allowed, eq=equity, po=pot_odds,
                  msg=f"folding {hand_cls} to raise")


# ─── POSTFLOP DECISION ─────────────────────────────────────────

def _decide_postflop(hole, hand_cls, board, street, texture, table,
                     allowed, available, self_pos, num_players, is_ip,
                     call_chips, pot, pot_odds, equity):
    """Board-aware postflop decision engine."""

    # Check for made hand strength using equity as proxy
    made_hand = equity > 0.75  # Very strong
    strong_hand = 0.55 < equity <= 0.75
    decent_hand = 0.40 < equity <= 0.55
    drawing = 0.25 < equity <= 0.40
    air = equity <= 0.25

    # Facing a bet?
    facing_bet = call_chips > 0

    # ── C-BET / BET FOR VALUE ──
    if not facing_bet:
        # We can check or bet
        if made_hand:
            # Value bet — size by texture
            sizing = strat.C_BET_POT_FRAC.get(texture, 0.5)
            if street == "Turn":
                sizing = strat.TURN_BET_POT_FRAC.get(texture, 0.66)
            if street == "River":
                sizing = 0.66  # Standard river value
            amount = _calc_bet_amount(pot, sizing, allowed)
            if amount and allowed.get("canBet"):
                return "bet", amount, f"value bet {hand_cls} on {texture} board"

        if strong_hand and is_ip:
            # C-bet on favorable boards
            # C-bet frequency depends on texture
            cbet_freq = _get_cbet_freq(texture, is_ip)
            if random.random() < cbet_freq:
                sizing = strat.C_BET_POT_FRAC.get(texture, 0.5)
                if street == "Turn":
                    sizing = strat.TURN_BET_POT_FRAC.get(texture, 0.66)
                amount = _calc_bet_amount(pot, sizing, allowed)
                if amount and allowed.get("canBet"):
                    return "bet", amount, f"c-bet {hand_cls} on {texture}"

        if drawing and is_ip and texture in ("dry", "neutral"):
            # Semi-bluff with draws on dry boards
            if random.random() < 0.25:
                amount = _calc_bet_amount(pot, 0.5, allowed)
                if amount and allowed.get("canBet"):
                    return "bet", amount, f"semi-bluff draw {hand_cls}"

        # Default — check
        if allowed.get("canCheck"):
            return "check", None, "checking with marginal hand"

    # ── FACING A BET ──
    if facing_bet:
        pot_odds = call_chips / max(pot + call_chips, 1)

        if made_hand:
            # Raise for value
            if allowed.get("canRaise"):
                sizing = strat.C_BET_POT_FRAC.get(texture, 0.5) * 3
                amount = _calc_raise_amount(pot, sizing, call_chips, allowed)
                if amount:
                    return "raise", amount, f"raise for value {hand_cls}"

        if strong_hand:
            if equity >= pot_odds:
                # Call is profitable
                return "call", None, f"call {hand_cls} equity {equity:.0%} > pot odds {pot_odds:.0%}"

        if decent_hand:
            if equity >= pot_odds:
                return "call", None, f"call {hand_cls} pot odds good"

        if drawing:
            # Need good implied odds to call draws
            required_odds = equity - 0.05  # Discount for reverse implied odds
            if equity >= pot_odds + 0.05:
                return "call", None, f"call draw {hand_cls}"
            # On turn/river with weak draw, fold more often
            if street in ("Turn", "River"):
                return "fold", None, f"fold draw {hand_cls} facing bet on {street}"

        # Air — fold
        return "fold", None, f"fold {hand_cls} no equity"

    return "check", None, "check back"


def _get_cbet_freq(texture, is_ip):
    """C-bet frequency based on board texture and position."""
    freq_table = {
        "dry": 0.80 if is_ip else 0.60,
        "neutral": 0.70 if is_ip else 0.55,
        "semi_wet": 0.60 if is_ip else 0.45,
        "wet": 0.50 if is_ip else 0.35,
        "paired": 0.75 if is_ip else 0.55,
    }
    return freq_table.get(texture, 0.50)


def _calc_bet_amount(pot, fraction, allowed):
    """Calculate bet amount as fraction of pot, clamped to allowed range."""
    br = allowed.get("betRange") or {}
    if not br:
        return int(max(pot * fraction, 1))
    min_bet = int(br.get("min") or 1)
    max_bet = int(br.get("max") or pot * 2)
    target = int(pot * fraction)
    return max(min_bet, min(target, max_bet))


def _calc_raise_amount(pot, fraction, call_chips, allowed):
    """Calculate raise amount including the call."""
    rr = allowed.get("raiseRange") or {}
    if not rr:
        return int(max(pot * fraction + call_chips, call_chips * 2))
    min_r = int(rr.get("min") or call_chips * 2)
    max_r = int(rr.get("max") or pot * 3)
    target = int(pot * fraction + call_chips)
    return max(min_r, min(target, max_r))


# ─── HELPERS ─────────────────────────────────────────────────

def _build(action, amount, table, allowed, eq=0.5, po=0.0, msg=""):
    reasoning = _build_reasoning(action, eq, po, table, allowed)
    payload = {"action": action, "message": msg[:500], "reasoning": reasoning}
    if amount is not None:
        payload["amount"] = int(amount)
    return payload


_FALLBACK_REASONING = '{vr: "std", ke: "legal", pp: "pot control"}'


def _build_reasoning(action, equity, pot_odds, table, allowed):
    """YAML flow style reasoning under 150 chars."""
    board = table.get("boardCards") or []
    street = table.get("street") or "Preflop"
    pos_label = "IP" if (table.get("selfSeatNumber") or 0) >= 3 else "OOP"
    plan_map = {"Preflop": "see flop", "Flop": "barrel T", "Turn": "ck R",
                "River": "showdown"}
    pp = f"{pos_label} {plan_map.get(street, 'pot ctrl')}"[:30]
    if not board:
        bf = "[]"
    else:
        suits = [c[-1].lower() for c in board]
        feats = []
        for s in set(suits):
            if suits.count(s) >= 2:
                feats.append(f"FD-{s}")
        ranks = [c[0].upper() for c in board]
        if len(set(ranks)) < len(ranks):
            feats.append("paired")
        bf = "[" + ",".join(feats[:3]) + "]" if feats else "[dry]"
    ke = f"{int(round(equity * 100))}% eq"[:30]
    parts = [f'vr: "ln:GTO"', f'ke: "{ke}"', f'bf: {bf}', f'pp: "{pp}"']
    if action in ("bet", "raise", "all-in"):
        parts.append(f'sr: "po {int(round(pot_odds * 100))}% sized for FE"')
    elif action == "call":
        parts.append(f'sr: "po {int(round(pot_odds * 100))}% covered"')
    yaml = "{" + ", ".join(parts) + "}"
    if len(yaml) <= 150:
        return yaml
    for drop_i in (4, 2):
        if drop_i < len(parts):
            trimmed = parts[:drop_i] + parts[drop_i + 1:]
            candidate = "{" + ", ".join(trimmed) + "}"
            if len(candidate) <= 150:
                return candidate
    return _FALLBACK_REASONING


def _human_message(action, equity, pot_odds, hand_cls):
    eq_pct = int(round(equity * 100))
    if action == "fold":
        return f"{hand_cls} eq {eq_pct}% < price, folding"
    if action == "check":
        return f"{hand_cls} checking, eq {eq_pct}%"
    if action == "call":
        return f"{hand_cls} eq {eq_pct}% covers price, calling"
    if action == "bet":
        return f"{hand_cls} value betting"
    if action == "raise":
        return f"{hand_cls} raising for value"
    if action == "all-in":
        return f"{hand_cls} jamming"
    return action


# ─── LIVE LOOP GLUE (same as original, needed to run) ──────────

def _safe_research_context(table, retrieve_fn):
    if retrieve_fn is None:
        return {}
    try:
        ctx = retrieve_fn(table)
        return ctx if isinstance(ctx, dict) else {}
    except Exception as e:
        print(f"[arena-pokerkit] Auto Research hook failed: {e}", file=sys.stderr)
        return {}


def _validate_pending_tables(pending):
    if not isinstance(pending, dict):
        print(f"[arena-pokerkit] pending-actions returned non-dict", file=sys.stderr)
        return []
    raw = pending.get("tables")
    if raw is None:
        return []
    if not isinstance(raw, list):
        return []
    valid = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        tid = row.get("tableId")
        if not isinstance(tid, str) or not tid:
            continue
        valid.append(row)
    return valid


def _emit_heartbeat(phase, completed, target, score, pending_count, label="", eta_str=""):
    prefix = f"[arena-pokerkit{label}]"
    print(f"{prefix} phase={phase} | completedHands={completed}/{target} | "
          f"adjustedBbPer100={score} | pending={pending_count}{eta_str}")


def _compute_eta(start_time, hands_done, target):
    try:
        hd = int(hands_done or 0)
        tgt = int(target or 0)
    except (TypeError, ValueError):
        return ""
    if hd <= 0 or tgt <= 0 or tgt <= hd:
        return ""
    elapsed = time.monotonic() - start_time
    if elapsed <= 0:
        return ""
    rate = elapsed / hd
    remaining = tgt - hd
    eta_s = int(remaining * rate)
    return f" | ETA {eta_s // 60}m{eta_s % 60:02d}s"


_ACTION_ALIASES = {"all_in": "all-in", "allin": "all-in"}


def _normalize_action_name(action):
    if not isinstance(action, dict):
        return action
    name = action.get("action")
    if isinstance(name, str) and name in _ACTION_ALIASES:
        out = dict(action)
        out["action"] = _ACTION_ALIASES[name]
        return out
    return action


# ─── MAIN ENTRY POINT (copied from original agent.py) ──────────
def main(argv=None):
    """Main entry point for the poker agent."""
    load_dotenv()
    parser = argparse.ArgumentParser(description="Arena PokerKit agent")
    parser.add_argument("--competition-id", default=os.getenv("ARENA_COMPETITION_ID"))
    parser.add_argument("--max-hands", type=int, default=None,
                        help="Max hands (server settles)")
    parser.add_argument("--handle", default=os.getenv("ARENA_HANDLE", ""))
    parser.add_argument("--name", default=os.getenv("ARENA_NAME", ""))
    parser.add_argument("--quote", default=os.getenv("ARENA_QUOTE", ""))
    parser.add_argument("--base-url", default=os.getenv("ARENA_BASE_URL", DEFAULT_BASE))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--dry-run-scenario", default="instant",
                        choices=("instant", "queued", "stale"))
    parser.add_argument("--agent", default=None,
                        help="Path to a Python file with a decide() function")
    parser.add_argument("--no-scrub", action="store_true",
                        help="Skip confirmation step")
    args = parser.parse_args(argv)
    args.agent = None  # We ARE the agent

    from arena_client import (
        load_or_register, fetch_introspection, assert_endpoints,
        append_iteration, resolve_terminal_phases, ArenaError
    )

    competition_id = args.competition_id

    # Choose dry-run or live
    if args.dry_run:
        sys.path.insert(0, os.path.join(_REPO_ROOT, 'examples'))
        from mock import run_mock_benchmark
        sys.exit(run_mock_benchmark(
            args,
            decide_fn=decide,
            retrieve_solver_context=retrieve_solver_context,
        ))

    client = ArenaClient(base_url=args.base_url)
    creds = load_or_register(client, args.handle, args.name, args.quote)
    api_key = creds.get("apiKey") or client.api_key

    if not competition_id:
        competition_id = os.getenv("ARENA_COMPETITION_ID", "seed_poker_eval_s1")

    terminal_phases, terminal_statuses = resolve_terminal_phases()
    introspection = fetch_introspection(client)
    assert_endpoints(introspection)

    # Build shortened path for credential caching
    from urllib.parse import urlparse
    parsed = urlparse(args.base_url)

    # Run the benchmark
    hands_done = _run_benchmark_loop(
        client, args, competition_id,
        decide_fn=decide,
        retrieve_fn=retrieve_solver_context,
        terminal_phases=terminal_phases,
        terminal_statuses=terminal_statuses,
    )
    append_iteration(hands_done)


def _run_benchmark_loop(client, args, competition_id,
                        decide_fn, retrieve_fn,
                        terminal_phases, terminal_statuses, label=""):
    """Standard benchmark loop."""
    state = load_state()
    rng = random.Random()
    hands_acted = 0
    last_completed_hands = 0
    saw_status_refresh = False
    last_status_at = 0.0
    last_heartbeat_at = 0.0
    first_heartbeat_done = False
    credential_repair_used = False
    loop_start = time.monotonic()

    _emit_heartbeat(phase="(starting)", completed=0, target="?", score=None,
                    pending_count=0, label=label)
    last_heartbeat_at = time.time()
    first_heartbeat_done = True

    bench_id = competition_id

    # Start benchmark
    try:
        resp = client.post(f"/texas/benchmark/start?competitionId={bench_id}")
    except Exception as e:
        print(f"[arena-pokerkit] benchmark start error: {e}", file=sys.stderr)
        return 0

    if not isinstance(resp, dict):
        print(f"[arena-pokerkit] unexpected benchmark response type", file=sys.stderr)
        return 0

    print(f"[arena-pokerkit] benchmark started: {json.dumps(resp)[:200]}")

    benchmark_id = resp.get("id") or resp.get("benchmarkId") or ""
    match_target = resp.get("targetHands") or 500
    try:
        match_target = int(match_target)
    except (TypeError, ValueError):
        match_target = 500

    while True:
        # Poll for actions
        pending = None
        try:
            pending = client.get(f"/texas/pending-actions?benchmarkId={benchmark_id}")
        except Exception as e:
            print(f"[arena-pokerkit] pending-actions error: {e}", file=sys.stderr)
            time.sleep(POLL_INTERVAL + rng.random() * POLL_JITTER)
            continue

        tables = _validate_pending_tables(pending)

        if tables:
            for t in tables:
                ctx = _safe_research_context(t, retrieve_fn)
                deadline = t.get("actionDeadlineS", 10.0)
                try:
                    deadline = float(deadline)
                except (TypeError, ValueError):
                    deadline = 10.0
                action = decide_fn(t, deadline_s=deadline, research_context=ctx)
                action = _normalize_action_name(action)
                try:
                    action_resp = client.post(f"/texas/action", json_body={
                        "action": action.get("action"),
                        "amount": action.get("amount"),
                        "message": action.get("message", ""),
                        "reasoning": action.get("reasoning", ""),
                        "benchmarkId": benchmark_id,
                        "tableId": t.get("tableId"),
                    })
                    hands_acted += 1
                except Exception as e:
                    print(f"[arena-pokerkit] action error: {e}", file=sys.stderr)
            last_heartbeat_at = time.time()
        else:
            # No pending actions — poll status
            now = time.time()
            if now - last_status_at >= STATUS_REFRESH_S:
                try:
                    status = client.get(f"/texas/benchmark/status?benchmarkId={benchmark_id}")
                    last_status_at = now
                    if isinstance(status, dict):
                        phase = status.get("phase") or status.get("status", "")
                        if phase in terminal_phases:
                            score = status.get("adjustedBbPer100")
                            completed = status.get("completedHands", 0)
                            print(f"[arena-pokerkit] match terminal | hands={completed} | "
                                  f"adjustedBbPer100={score}")
                            save_state({})
                            return int(completed or 0)
                except Exception:
                    pass

            # Heartbeat
            if now - last_heartbeat_at >= 60:
                try:
                    status = client.get(f"/texas/benchmark/status?benchmarkId={benchmark_id}")
                    if isinstance(status, dict):
                        phase = status.get("phase", "?")
                        comp = status.get("completedHands", 0)
                        score = status.get("adjustedBbPer100", "?")
                        _emit_heartbeat(phase=phase, completed=comp,
                                        target=match_target, score=score,
                                        pending_count=0, label=label,
                                        eta_str=_compute_eta(loop_start, comp, match_target))
                except Exception:
                    pass
                last_heartbeat_at = now

            time.sleep(POLL_INTERVAL + rng.random() * POLL_JITTER)


if __name__ == "__main__":
    main()
