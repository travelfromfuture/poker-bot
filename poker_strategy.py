"""Poker Strategy — GTO-TAG Hybrid Engine
Encoded ranges from top pros: Ivey (aggression), Negreanu (range reading),
Dwan (bluffs), Hellmuth (TAG), Brunson (position)."""

# ===== POSITIONS (6-max) =====
UTG, MP, CO, BTN, SB, BB = 0, 1, 2, 3, 4, 5
POSITION_NAMES = ["UTG", "MP", "CO", "BTN", "SB", "BB"]

Suits = "cdhs"
Ranks = "23456789TJQKA"

# ===== PREFLOP RANGES =====

# UTG — tightest, ~16% of hands
UTG_OPEN = {
    "22","33","44","55","66","77","88","99","TT","JJ","QQ","KK","AA",
    "ATs","AJs","AQs","AKs","ATo","AJo","AQo","AKo",
    "KTs","KJs","KQs","KQo",
    "QTs","QJs",
    "JTs",
    "T9s","98s","87s",
}

# MP — adds suited aces and connectors, ~22%
MP_OPEN = UTG_OPEN | {
    "A9s","A8s","A7s","A6s","A5s","A9o",
    "K9s","KTo",
    "Q9s",
    "J9s",
    "T8s",
    "97s","86s","76s",
}

# CO — wider, ~30%
CO_OPEN = MP_OPEN | {
    "A4s","A3s","A2s","A8o","A7o","A6o","A5o","A4o","A3o","A2o",
    "K8s","K7s","K9o",
    "Q8s","QTo",
    "J8s","JTo",
    "T7s","T9o",
    "96s","85s","75s","65s","54s",
}

# BTN — maximum, ~45%
BTN_OPEN = CO_OPEN | {
    "K6s","K5s","K4s","K3s","K2s",
    "Q7s","Q6s","Q5s","Q4s","Q9o",
    "J7s","J6s",
    "T6s","T8o",
    "95s","84s","74s","64s",
    "K8o","K7o","K6o","K5o","K4o",
    "Q8o","Q7o",
    "J9o","J8o",
    "T7o","96o","86o","98o",
}

# SB — tighter than CO due to OOP postflop, ~28%
SB_OPEN = {
    "22","33","44","55","66","77","88","99","TT","JJ","QQ","KK","AA",
    "A2s","A3s","A4s","A5s","A6s","A7s","A8s","A9s","ATs","AJs","AQs","AKs",
    "A5o","A6o","A7o","A8o","A9o","ATo","AJo","AQo","AKo",
    "K6s","K7s","K8s","K9s","KTs","KJs","KQs",
    "KTo","KQo",
    "Q8s","Q9s","QTs","QJs",
    "J8s","J9s","JTs",
    "T7s","T8s","T9s",
    "97s","98s","87s","76s","65s","54s",
}

# BB — defending range (vs single raise), ~40%
BB_DEFEND = {
    "22","33","44","55","66","77","88","99","TT","JJ","QQ","KK","AA",
    "A2s","A3s","A4s","A5s","A6s","A7s","A8s","A9s","ATs","AJs","AQs","AKs",
    "A2o","A3o","A4o","A5o","A6o","A7o","A8o","A9o","ATo","AJo","AQo","AKo",
    "K2s","K3s","K4s","K5s","K6s","K7s","K8s","K9s","KTs","KJs","KQs",
    "KTo","KJo","KQo",
    "Q2s","Q3s","Q4s","Q5s","Q6s","Q7s","Q8s","Q9s","QTs","QJs",
    "QTo","QJo",
    "J7s","J8s","J9s","JTs",
    "T6s","T7s","T8s","T9s",
    "96s","97s","98s","87s","86s","76s","75s","65s","64s","54s",
}

OPEN_RANGES = {UTG: UTG_OPEN, MP: MP_OPEN, CO: CO_OPEN,
               BTN: BTN_OPEN, SB: SB_OPEN, BB: set()}

# 3-bet value
THREEBET_VALUE = {"JJ","QQ","KK","AA","AKs","AKo","AQs"}
THREEBET_BLUFF = {"A5s","A4s","KQs","KTs","T9s","76s","65s"}


# ===== BOARD TEXTURE CLASSIFIER =====

def classify_board(board_cards):
    """Classify board: dry / wet / semi_wet / paired / monotone"""
    if not board_cards:
        return "preflop"
    
    suits = [c[-1] for c in board_cards]
    ranks = []
    for c in board_cards:
        r = c[0]
        if r == "1":  # 10x notation
            r = "T"
        ranks.append(r)
    
    rank_order = "23456789TJQKA"
    rank_vals = [rank_order.index(r) if r in rank_order else 0 for r in ranks]
    
    features = []
    
    # Paired board (any pair on board)
    if len(set(ranks)) < len(ranks):
        features.append("paired")
    
    # Monotone
    if len(set(suits)) == 1:
        features.append("monotone")
    elif len(set(suits)) == 2:
        features.append("two_tone")
    
    # Connectedness (gaps between ranks)
    sorted_vals = sorted(rank_vals)
    gaps = sum(sorted_vals[i+1] - sorted_vals[i] - 1 for i in range(len(sorted_vals)-1))
    
    if gaps <= 0 and len(board_cards) >= 3:
        features.append("very_connected")
    elif gaps <= 2 and len(board_cards) >= 3:
        features.append("connected")
    else:
        features.append("disconnected")
    
    if "A" in ranks:
        features.append("A_high")
    
    # Final classification
    n_opponents = board_cards.count if hasattr(board_cards, 'count') else 0
    if "monotone" in features:
        return "wet"
    if "very_connected" in features and "paired" not in features:
        return "wet"
    if "connected" in features and ("two_tone" in features or len(board_cards) >= 4):
        return "semi_wet"
    if "paired" in features and "connected" not in features:
        return "dry"
    if "disconnected" in features and "two_tone" not in features:
        return "dry"
    if "disconnected" in features and ("paired" in features or "A_high" in features):
        return "dry"
    return "neutral"


# ===== BET SIZING =====

C_BET_POT_FRAC = {
    "dry": 0.33,
    "neutral": 0.50,
    "semi_wet": 0.55,
    "wet": 0.66,
    "paired": 0.33,
}

TURN_BET_POT_FRAC = {
    "dry": 0.50,
    "neutral": 0.66,
    "semi_wet": 0.66,
    "wet": 0.75,
    "paired": 0.50,
}


# ===== HAND UTILITIES =====

def hand_class(hole):
    """Normalize AhKh -> AKs"""
    if not hole or len(hole) != 2:
        return ""
    r1, s1 = _norm_rank(hole[0]), hole[0][-1].lower()
    r2, s2 = _norm_rank(hole[1]), hole[1][-1].lower()
    ranks = "23456789TJQKA"
    if ranks.index(r1) < ranks.index(r2):
        r1, r2 = r2, r1
        s1, s2 = s2, s1
    if r1 == r2:
        return r1 + r2
    return f"{r1}{r2}{'s' if s1 == s2 else 'o'}"

def _norm_rank(card):
    r = card[0].upper()
    if card.startswith("10"):
        return "T"
    return r

def get_hand_strength(hand_class_name):
    """Quick hand category for preflop decisions"""
    if hand_class_name in ("AA","KK","QQ","JJ","AKs"):
        return 5  # Premium
    if hand_class_name in ("TT","AKo","AQs","99","AJs","KQs"):
        return 4  # Strong
    if hand_class_name in ("88","AQo","ATs","KJs","QJs","JTs","77","KQo"):
        return 3  # Playable
    if hand_class_name in ("66","55","AJo","ATo","KJo","QJo","JTo","T9s"):
        return 2  # Marginal
    return 1  # Weak

def count_hand(hand_class_name, rank_order="23456789TJQKA"):
    """Rank poker hand by premiumness"""
    strength = get_hand_strength(hand_class_name)
    return strength
