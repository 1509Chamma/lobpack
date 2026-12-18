import Mathlib

/-!
# The square-root law for checkpoint spacing

A reader that wants to start mid-file needs the book's state somewhere before the target event.
If a checkpoint of `S` bits is stored every `K` events, the file grows by `S / K` bits per event,
and a random access costs about `c * K` units of work (load the checkpoint, then decode and replay
on average a fixed fraction of a segment of `K` events; `c` absorbs that fraction and the per-event
decode and replay rates). In lobpack's measurements (`bench/results/r80_checkpoint_spacing.txt`)
`S = L * b` with `L` live orders and `b ≈ 34–35` bits per live order, and `c = t_s + t_r / 2`.

The total `S / K + c * K` (size plus a price times access work; fold the price into `c`) is
minimised at `K* = √(S / c)` with minimum `2 √(S c)` (AM–GM). Over whole numbers `K ≥ 1` the best
spacing is `⌊K*⌋` or `⌈K*⌉`, because the cost falls up to `K*` and rises after it.

Classical (it is the Young/Daly checkpoint interval); formalised here because the index design
rests on it.
-/

namespace LobBound

/-- Added cost of a checkpoint every `K` events: `S / K` bits per event plus `c * K` access work. -/
noncomputable def checkpointCost (S c K : ℝ) : ℝ := S / K + c * K

/-- The optimal spacing `K* = √(S / c)`. -/
noncomputable def optSpacing (S c : ℝ) : ℝ := Real.sqrt (S / c)

/-- Key identity: `S/K + cK - 2√(Sc) = (√S - √c·K)² / K`. -/
lemma checkpointCost_sub_two_sqrt {S c K : ℝ} (hS : 0 ≤ S) (hc : 0 ≤ c) (hK : 0 < K) :
    checkpointCost S c K - 2 * Real.sqrt (S * c)
      = (Real.sqrt S - Real.sqrt c * K) ^ 2 / K := by
  have hs := Real.sq_sqrt hS
  have ht := Real.sq_sqrt hc
  rw [Real.sqrt_mul hS, checkpointCost]
  field_simp
  linear_combination (-1 : ℝ) * hs + (-K ^ 2) * ht

/-- **AM–GM lower bound.** Whatever the spacing, size plus access work is at least `2√(Sc)`. -/
theorem two_sqrt_le_checkpointCost {S c K : ℝ} (hS : 0 ≤ S) (hc : 0 ≤ c) (hK : 0 < K) :
    2 * Real.sqrt (S * c) ≤ checkpointCost S c K := by
  have h := checkpointCost_sub_two_sqrt hS hc hK
  have : 0 ≤ (Real.sqrt S - Real.sqrt c * K) ^ 2 / K := by positivity
  linarith

lemma sqrt_mul_optSpacing {S c : ℝ} (hc : 0 < c) :
    Real.sqrt c * optSpacing S c = Real.sqrt S := by
  rw [optSpacing, ← Real.sqrt_mul hc.le, mul_div_cancel₀ _ hc.ne']

lemma optSpacing_pos {S c : ℝ} (hS : 0 < S) (hc : 0 < c) : 0 < optSpacing S c :=
  Real.sqrt_pos.mpr (div_pos hS hc)

lemma optSpacing_sq {S c : ℝ} (hS : 0 ≤ S) (hc : 0 ≤ c) : optSpacing S c ^ 2 = S / c :=
  Real.sq_sqrt (div_nonneg hS hc)

/-- **The bound is attained at `K* = √(S/c)`.** -/
theorem checkpointCost_optSpacing {S c : ℝ} (hS : 0 < S) (hc : 0 < c) :
    checkpointCost S c (optSpacing S c) = 2 * Real.sqrt (S * c) := by
  have h := checkpointCost_sub_two_sqrt hS.le hc.le (optSpacing_pos hS hc)
  rw [sqrt_mul_optSpacing hc, sub_self] at h
  simp at h
  linarith

/-- **`K*` is the only minimiser on `K > 0`.** -/
theorem checkpointCost_eq_min_iff {S c K : ℝ} (hS : 0 < S) (hc : 0 < c) (hK : 0 < K) :
    checkpointCost S c K = 2 * Real.sqrt (S * c) ↔ K = optSpacing S c := by
  constructor
  · intro h
    have h2 := checkpointCost_sub_two_sqrt hS.le hc.le hK
    rw [h, sub_self] at h2
    have h3 : (Real.sqrt S - Real.sqrt c * K) ^ 2 = 0 := by
      rcases (div_eq_zero_iff.mp h2.symm) with h4 | h4
      · exact h4
      · exact absurd h4 hK.ne'
    have h4 : Real.sqrt c * K = Real.sqrt c * optSpacing S c := by
      rw [sqrt_mul_optSpacing hc]
      have := pow_eq_zero_iff (n := 2) (by norm_num) |>.mp h3
      linarith
    exact mul_left_cancel₀ (Real.sqrt_pos.mpr hc).ne' h4
  · rintro rfl
    exact checkpointCost_optSpacing hS hc

/-- **Square-root law, as a minimisation statement on `K > 0`.** -/
theorem isMinOn_checkpointCost {S c : ℝ} (hS : 0 < S) (hc : 0 < c) :
    IsMinOn (checkpointCost S c) (Set.Ioi 0) (optSpacing S c) := by
  intro K hK
  show checkpointCost S c (optSpacing S c) ≤ checkpointCost S c K
  rw [checkpointCost_optSpacing hS hc]
  exact two_sqrt_le_checkpointCost hS.le hc.le hK

/-- Difference of costs at two spacings: `f a - f b = (b - a)(S - c a b) / (a b)`. -/
lemma checkpointCost_sub (S c : ℝ) {a b : ℝ} (ha : 0 < a) (hb : 0 < b) :
    checkpointCost S c a - checkpointCost S c b = (b - a) * (S - c * a * b) / (a * b) := by
  unfold checkpointCost
  field_simp
  ring

/-- The cost falls on `(0, K*]`. -/
theorem checkpointCost_antitoneOn {S c a b : ℝ} (hS : 0 ≤ S) (hc : 0 < c) (ha : 0 < a)
    (hab : a ≤ b) (hb : b ≤ optSpacing S c) :
    checkpointCost S c b ≤ checkpointCost S c a := by
  have hb0 : 0 < b := lt_of_lt_of_le ha hab
  have hprod : a * b ≤ S / c := by
    rw [← optSpacing_sq hS hc.le, sq]
    exact mul_le_mul (hab.trans hb) hb hb0.le (hb0.le.trans hb)
  have hcab : c * a * b ≤ S := by
    have := mul_le_mul_of_nonneg_left hprod hc.le
    rwa [mul_div_cancel₀ _ hc.ne', ← mul_assoc] at this
  have h := checkpointCost_sub S c ha hb0
  have : 0 ≤ (b - a) * (S - c * a * b) / (a * b) := by
    apply div_nonneg _ (mul_pos ha hb0).le
    exact mul_nonneg (by linarith) (by linarith)
  linarith

/-- The cost rises on `[K*, ∞)`. -/
theorem checkpointCost_monotoneOn {S c a b : ℝ} (hS : 0 ≤ S) (hc : 0 < c)
    (ha : optSpacing S c ≤ a) (hab : a ≤ b) :
    checkpointCost S c a ≤ checkpointCost S c b := by
  have hK0 : 0 ≤ optSpacing S c := Real.sqrt_nonneg _
  rcases (hK0.trans ha).eq_or_lt with ha0 | ha0
  · -- `a = 0` forces `K* = 0`, i.e. `S = 0`; then the cost is `c K`, increasing
    have hk : optSpacing S c = 0 := le_antisymm (ha0 ▸ ha) hK0
    have hS0 : S / c = 0 := by rw [← optSpacing_sq hS hc.le, hk]; norm_num
    have hS0' : S = 0 := by
      rcases div_eq_zero_iff.mp hS0 with h | h
      · exact h
      · exact absurd h hc.ne'
    subst hS0'
    unfold checkpointCost
    simp only [zero_div, zero_add]
    exact mul_le_mul_of_nonneg_left hab hc.le
  have hb0 : 0 < b := lt_of_lt_of_le ha0 hab
  have hprod : S / c ≤ a * b := by
    rw [← optSpacing_sq hS hc.le, sq]
    exact mul_le_mul ha (ha.trans hab) hK0 ha0.le
  have hcab : S ≤ c * a * b := by
    have := mul_le_mul_of_nonneg_left hprod hc.le
    rwa [mul_div_cancel₀ _ hc.ne', ← mul_assoc] at this
  have h := checkpointCost_sub S c ha0 hb0
  have : (b - a) * (S - c * a * b) / (a * b) ≤ 0 := by
    apply div_nonpos_of_nonpos_of_nonneg _ (mul_pos ha0 hb0).le
    exact mul_nonpos_of_nonneg_of_nonpos (by linarith) (by linarith)
  linarith

/-- **Discrete square-root law.** Among whole-number spacings `K ≥ 1`, one of `⌊K*⌋` and `⌈K*⌉`
(whichever is positive and cheaper) is optimal. -/
theorem exists_floor_or_ceil_optimal {S c : ℝ} (hS : 0 < S) (hc : 0 < c) :
    ∃ m ∈ ({⌊optSpacing S c⌋₊, ⌈optSpacing S c⌉₊} : Finset ℕ), 0 < m ∧
      ∀ n : ℕ, 0 < n → checkpointCost S c m ≤ checkpointCost S c n := by
  set k := optSpacing S c with hk
  have hk0 : 0 < k := optSpacing_pos hS hc
  have hceil : 0 < ⌈k⌉₊ := Nat.ceil_pos.mpr hk0
  -- spacings above `K*` are beaten by `⌈K*⌉`
  have above : ∀ n : ℕ, k < n → checkpointCost S c ⌈k⌉₊ ≤ checkpointCost S c n := by
    intro n hn
    exact checkpointCost_monotoneOn hS.le hc (Nat.le_ceil k)
      (by exact_mod_cast Nat.ceil_le.mpr hn.le)
  -- spacings `1 ≤ n ≤ K*` are beaten by `⌊K*⌋`
  have below : ∀ n : ℕ, 0 < n → (n : ℝ) ≤ k →
      checkpointCost S c ⌊k⌋₊ ≤ checkpointCost S c n := by
    intro n hn hnk
    exact checkpointCost_antitoneOn hS.le hc (by exact_mod_cast hn)
      (by exact_mod_cast Nat.le_floor hnk) (Nat.floor_le hk0.le)
  by_cases hf : ⌊k⌋₊ = 0
  · refine ⟨⌈k⌉₊, by simp, hceil, fun n hn => ?_⟩
    rcases le_or_gt (n : ℝ) k with hnk | hnk
    · have := Nat.le_floor hnk; omega
    · exact above n hnk
  · by_cases hcmp : checkpointCost S c ⌊k⌋₊ ≤ checkpointCost S c ⌈k⌉₊
    · refine ⟨⌊k⌋₊, by simp, Nat.pos_of_ne_zero hf, fun n hn => ?_⟩
      rcases le_or_gt (n : ℝ) k with hnk | hnk
      · exact below n hn hnk
      · exact hcmp.trans (above n hnk)
    · push Not at hcmp
      refine ⟨⌈k⌉₊, by simp, hceil, fun n hn => ?_⟩
      rcases le_or_gt (n : ℝ) k with hnk | hnk
      · exact hcmp.le.trans (below n hn hnk)
      · exact above n hnk

/-- **The format's trade-off.** With `L` live orders at `b` bits each (a full checkpoint is
`S = L b` bits), access work `c` per event of segment and a price `λ` (bits per event that one
unit of access work is worth), the cost `L b / K + λ c K` is at least `2 √(λ c L b)`, with
equality exactly at `K = √(L b / (λ c))`. The cost grows only as `√(L b)`: halving the bits per
checkpoint lowers the best achievable cost by a factor `√2`, whatever `K` is. -/
theorem checkpoint_tradeoff {L b lam c K : ℝ} (hL : 0 < L) (hb : 0 < b) (hlam : 0 < lam)
    (hc : 0 < c) (hK : 0 < K) :
    2 * Real.sqrt (L * b * (lam * c)) ≤ L * b / K + lam * c * K ∧
      (L * b / K + lam * c * K = 2 * Real.sqrt (L * b * (lam * c))
        ↔ K = Real.sqrt (L * b / (lam * c))) :=
  ⟨two_sqrt_le_checkpointCost (by positivity) (by positivity) hK,
    checkpointCost_eq_min_iff (by positivity) (by positivity) hK⟩

end LobBound

#print axioms LobBound.two_sqrt_le_checkpointCost
#print axioms LobBound.checkpointCost_optSpacing
#print axioms LobBound.checkpointCost_eq_min_iff
#print axioms LobBound.isMinOn_checkpointCost
#print axioms LobBound.exists_floor_or_ceil_optimal
#print axioms LobBound.checkpoint_tradeoff
