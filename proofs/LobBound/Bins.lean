import Mathlib

/-!
# Quarter-octave bins round trip

Model of the mode-2 branch of `_enc` / `_dec` in `legacy/kraken.py`. A value `v` is
shifted to `u = v + 1 ≥ 1`. With `b = ⌊log₂ u⌋` (the bit length minus one), the two bits
just below the leading one pick one of four bins in the octave `[2^b, 2^(b+1))`; the
symbol `4*b + sub` is Huffman coded and the remaining `nraw = b - 2` low bits are stored raw.
For `b < 2` there are no raw bits and `sub = u - 2^b` directly.

Modelling notes (differences from the Python):
* Python only takes this branch when every value is below `2^62` (so `b ≤ 62` and the
  symbol fits in a `uint8`), and `_dec` rejects `b > 61`. Here `v` is any natural number,
  so the theorem covers the idealised codec; the Python range is a special case.
* Python packs `low` into a bit stream of `nraw` bits; here `low` is kept as a number.
  `low < 2^nraw` is proved below, so it fits in its `nraw` bits.
* `Nat.log 2 u` plays the role of `_bitlen(u)` (exact for `u ≥ 1`).
-/

namespace LobBound.Bins

/-- Encode `v` as `(symbol, low)`. -/
def binEncode (v : ℕ) : ℕ × ℕ :=
  let u := v + 1
  let b := Nat.log 2 u
  let nraw := b - 2
  let sub := if 2 ≤ b then (u >>> nraw) % 4 else u - 2 ^ b
  (4 * b + sub, u % 2 ^ nraw)

/-- Decode `(symbol, low)` back to the value. -/
def binDecode (sym low : ℕ) : ℕ :=
  let b := sym / 4
  let sub := sym % 4
  let nraw := b - 2
  let u := if 2 ≤ b then ((4 + sub) <<< nraw) ||| low else 2 ^ b + sub
  u - 1

/-- The bin index inside the octave. -/
def binSub (v : ℕ) : ℕ :=
  let u := v + 1
  let b := Nat.log 2 u
  if 2 ≤ b then (u >>> (b - 2)) % 4 else u - 2 ^ b

lemma binEncode_eq (v : ℕ) :
    binEncode v = (4 * Nat.log 2 (v + 1) + binSub v, (v + 1) % 2 ^ (Nat.log 2 (v + 1) - 2)) :=
  rfl

/-- **The bin index is below 4**, so the symbol of a value with `⌊log₂ (v+1)⌋ = b` lies in
`[4*b, 4*b + 3]`. Holds for every `v`. -/
theorem binSub_lt_four (v : ℕ) : binSub v < 4 := by
  unfold binSub
  simp only
  split_ifs with hb
  · exact Nat.mod_lt _ (by norm_num)
  · have h1 := Nat.lt_pow_succ_log_self (by norm_num : 1 < 2) (v + 1)
    have hb' : Nat.log 2 (v + 1) ≤ 1 := by omega
    have : 2 ^ Nat.log 2 (v + 1) ≤ 2 := by
      calc 2 ^ Nat.log 2 (v + 1) ≤ 2 ^ 1 := Nat.pow_le_pow_right (by norm_num) hb'
        _ = 2 := by norm_num
    rw [pow_succ] at h1
    omega

/-- The raw low part fits in its `nraw = ⌊log₂ (v+1)⌋ - 2` bits. -/
theorem binEncode_low_lt (v : ℕ) :
    (binEncode v).2 < 2 ^ (Nat.log 2 (v + 1) - 2) := by
  rw [binEncode_eq]
  exact Nat.mod_lt _ (by positivity)

/-- **Quarter-octave bin round trip.** For every natural number `v` (no upper limit),
decoding the symbol and low bits produced by `binEncode v` gives back `v`.
Assumes nothing; the Python's `v < 2^62` restriction is not needed for correctness. -/
theorem binDecode_binEncode (v : ℕ) :
    binDecode (binEncode v).1 (binEncode v).2 = v := by
  have hsub := binSub_lt_four v
  rw [binEncode_eq]
  simp only [binDecode]
  set u := v + 1 with hu
  set b := Nat.log 2 u with hbdef
  have hdiv : (4 * b + binSub v) / 4 = b := by omega
  have hmod : (4 * b + binSub v) % 4 = binSub v := by omega
  rw [hdiv, hmod]
  have hlo : 2 ^ b ≤ u := Nat.pow_log_le_self 2 (by omega)
  have hhi : u < 2 ^ (b + 1) := Nat.lt_pow_succ_log_self (by norm_num) u
  split_ifs with hb
  · -- b ≥ 2: the top three bits of `u` are `1, sub`, then `nraw` raw bits
    have hsubdef : binSub v = (u >>> (b - 2)) % 4 := by
      simp only [binSub, ← hu, ← hbdef, hb, ite_true]
    rw [hsubdef, Nat.shiftRight_eq_div_pow]
    set n := b - 2 with hn
    have hpb : 2 ^ b = 2 ^ n * 4 := by
      have : b = n + 2 := by omega
      rw [this, pow_add]; norm_num
    have hpb1 : 2 ^ (b + 1) = 2 ^ n * 8 := by
      rw [pow_succ, hpb]; ring
    have hpos : 0 < 2 ^ n := by positivity
    have hq4 : 4 ≤ u / 2 ^ n := by
      rw [Nat.le_div_iff_mul_le hpos]; rw [hpb] at hlo; linarith
    have hq8 : u / 2 ^ n < 8 := by
      rw [Nat.div_lt_iff_lt_mul hpos]; rw [hpb1] at hhi; linarith
    have htop : 4 + (u / 2 ^ n) % 4 = u / 2 ^ n := by omega
    rw [htop, ← Nat.shiftLeft_add_eq_or_of_lt (Nat.mod_lt _ hpos), Nat.shiftLeft_eq]
    have := Nat.div_add_mod u (2 ^ n)
    rw [mul_comm] at this
    omega
  · -- b < 2: no raw bits, `sub = u - 2^b`
    have hsubdef : binSub v = u - 2 ^ b := by
      simp only [binSub, ← hu, ← hbdef, hb, ite_false]
    rw [hsubdef]
    omega

/-! ### Small examples (compare with Python: symbol `4*b+sub`, low bits `u & (2^nraw-1)`) -/

#eval binEncode 0              -- (0, 0)    u=1, b=0
#eval binEncode 1              -- (4, 0)    u=2, b=1, sub=0
#eval binEncode 2              -- (5, 0)    u=3, b=1, sub=1
#eval binEncode 127            -- (28, 0)   u=128, b=7
#eval binEncode 128            -- (28, 1)   u=129
#eval binEncode (2 ^ 62)       -- (248, 1)  u=2^62+1, b=62 (Python would not use mode 2 here)
#eval binEncode (2 ^ 62 - 1)   -- (248, 0)
#eval (List.range 300 ++ [2 ^ 62, 2 ^ 62 - 1, 2 ^ 64 + 12345]).all
        (fun v => binDecode (binEncode v).1 (binEncode v).2 == v)   -- true

end LobBound.Bins

#print axioms LobBound.Bins.binDecode_binEncode
#print axioms LobBound.Bins.binSub_lt_four
