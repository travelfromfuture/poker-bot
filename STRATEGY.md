# Poker Strategy — GTO-TAG Hybrid

## Playing Style
Tight-Aggressive (TAG) preflop, aggressive postflop. GTO-balanced in key spots.

## Preflop Ranges (6-max)

### Opening Ranges (raise to 2.5bb, 3bb from SB)

**UTG (Under the Gun):** 22+, AT+, KQ, A9s+, KTs+, QTs+, JTs, T9s, 98s, 87s
~16% of hands. Premium only.

**MP (Middle Position):** 22+, A9+, KT+, A5s+, K9s+, Q9s+, J9s+, T8s+, 98s, 87s, 76s
~22% of hands. Add suited connectors and wider Ax.

**CO (Cutoff):** 22+, A2+, K9+, QT+, A2s+, K7s+, Q8s+, J8s+, T7s+, 97s+, 86s+, 76s, 65s
~30% of hands. Open wider, exploit position.

**BTN (Button):** 22+, A2+, K7+, Q9+, J9+, T9+, A2s+, K2s+, Q7s+, J7s+, T6s+, 96s+, 85s+, 75s+, 64s+, 54s
~45% of hands. Maximum advantage with position.

**SB (Small Blind):** 22+, A5+, KT+, QJ, A2s+, K6s+, Q8s+, J8s+, T7s+, 97s+, 87s, 76s, 65s, 54s
~30% of hands. Smaller raise (2.5bb) due to positional disadvantage.

### 3-Bet Ranges (vs EP open)

**IP (BTN/CO vs UTG/MP):** JJ+, AK, AQ, A5s, KQs, T9s, 76s ~7%
Linear for value, include some suited connectors as semibluffs.

**OOP (Blinds vs CO/BTN):** TT+, AJ+, A3s-A5s, KTs+, QJs ~9%
Defend more, polarize with small suited aces.

### Calling Ranges (vs open)

- Call wide in position with suited connectors and pocket pairs (set mining)
- Fold marginal hands OOP
- 3-bet or fold from blinds vs EP

## Postflop Strategy

### C-Bet Frequencies

| Board Type | IP C-Bet | OOP C-Bet | Sizing |
|------------|----------|-----------|--------|
| Dry (K72r) | 80% | 60% | 33% pot |
| Paired (K99) | 70% | 55% | 33% pot |
| Wet (JT9ss) | 50% | 40% | 66-75% pot |
| A-high dry | 75% | 65% | 33% pot |

### Turn Strategy

- **IP:** Barrel good turns for range, check back draws that missed
- **OOP:** Donk bet only with strong hands + draws on favorable cards
- Barreling: Double barrel on cards that improve your range, check-fold on cards that don't

### River Strategy

- Thin value bet when opponent calls too wide
- Bluff catch against aggressive opponents with good bluff catchers
- Overbet polarize (2x pot) with nuts or air on rivers that complete draws

### Board Texture Adjustments

**Dry boards (rainbow, disconnected):** High c-bet frequency, small sizing.
**Wet boards (monotone, connected):** Lower c-bet frequency, larger sizing when you do bet.
**Paired boards:** C-bet frequently with overpairs+ but check with air.

## Adaptation Rules

1. **Vs Loose opponents:** Tighten preflop, value bet thinner, bluff less
2. **Vs Tight opponents:** Open wider, bluff more, fold to aggression
3. **Vs Aggressive opponents:** Trap more, call down lighter
4. **Vs Passive opponents:** Bet for value relentlessly, bluff at capped ranges

## Bet Sizing System

| Situation | Sizing |
|-----------|--------|
| Preflop open | 2.5-3bb |
| 3-bet IP | 8-9bb |
| 3-bet OOP | 10-12bb |
| C-bet dry | 33% pot |
| C-bet wet | 66-75% pot |
| Turn IP | 66% pot |
| Turn OOP | 75% pot |
| River value | 50-66% pot |
| River bluff | 66-100% pot |
