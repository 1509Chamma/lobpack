import Mathlib
import LobBound.SourceCoding

/-!
# Naming the order an event acts on

An execution, cancel, delete or replace event has to say which live order it acts on. lobpack
names it by its recency rank among the stock's live orders (`MoveToFront.lean`). This module
bounds what any such name must cost and what a simple recency-window code achieves.

Lower bounds (classical, from Kraft–McMillan and `SourceCoding.lean`):
* `exists_logb_le_length`: with `n` live orders, any uniquely decodable code naming one of them
  spends at least `log₂ n` bits on some order;
* `logb_le_expectedLength_uniform`: if every live order is equally likely, the average is at
  least `log₂ n` (the general case, average ≥ entropy, is `entropy_le_expectedLength`).

Upper bound (specific to lobpack's recency measurements, `bench/results/r84b_market_scale.txt`):
the *two-part code* `twoPartCode n k` writes a flag bit, then either the rank in a window of the
`k` newest orders in `⌈log₂ k⌉` bits or the rank among all `n` in `⌈log₂ n⌉` bits. It is
prefix-free and lossless (`twoPartCode_injective`, `twoPartCode_prefixFree`), and if the event
acts on one of the `k` newest with probability at least `π`, its average length is at most
`1 + π ⌈log₂ k⌉ + (1 - π) ⌈log₂ n⌉` (`expectedLength_twoPartCode_le`). With 96% of references in
the 64 newest and up to 8,192 live orders this is at most 7.28 bits (`recency_example`), against
13 bits for a flat rank and against the entropy, which no code can beat (`entropy_le_twoPart`).
-/

open InformationTheory

namespace LobBound

/-- Kraft's inequality for a uniquely decodable binary code on `Fin n` (from Mathlib's
Kraft–McMillan theorem). -/
lemma kraft_of_uniquelyDecodable {n : ℕ} (c : Fin n → List Bool) (hinj : Function.Injective c)
    (hud : IsUniquelyDecodable ((Finset.univ.image c : Finset (List Bool)) : Set (List Bool))) :
    ∑ i, (1 / 2 : ℝ) ^ (c i).length ≤ 1 := by
  classical
  have hk := hud.finsetSum_one_div_card_pow_length_le_one
  rw [Finset.sum_image (fun x _ y _ hxy => hinj hxy)] at hk
  simpa [Fintype.card_bool] using hk

/-- **Naming one of `n` live orders costs `log₂ n` bits for some order.** Any uniquely decodable
binary code that gives each of `n ≥ 1` live orders its own codeword spends at least `log₂ n`
bits (real logarithm, so this is sharper than the `⌊log₂ n⌋` of `Counting.lean`) on at least one
of them. -/
theorem exists_logb_le_length {n : ℕ} (hn : 0 < n) (c : Fin n → List Bool)
    (hinj : Function.Injective c)
    (hud : IsUniquelyDecodable ((Finset.univ.image c : Finset (List Bool)) : Set (List Bool))) :
    ∃ i, Real.logb 2 n ≤ (c i).length := by
  have hk := kraft_of_uniquelyDecodable c hinj hud
  have hn' : (0 : ℝ) < n := by exact_mod_cast hn
  have hsum : ∑ i : Fin n, (1 / 2 : ℝ) ^ (c i).length ≤ ∑ _i : Fin n, (1 / n : ℝ) := by
    rw [Finset.sum_const, Finset.card_univ, Fintype.card_fin, nsmul_eq_mul]
    field_simp
    exact hk
  have hne : (Finset.univ : Finset (Fin n)).Nonempty := Finset.univ_nonempty_iff.mpr ⟨⟨0, hn⟩⟩
  obtain ⟨i, -, hi⟩ := Finset.exists_le_of_sum_le hne hsum
  refine ⟨i, ?_⟩
  -- `(1/2)^ℓ ≤ 1/n` gives `n ≤ 2^ℓ`
  have h2 : (n : ℝ) ≤ 2 ^ (c i).length := by
    have hpos : (0 : ℝ) < 2 ^ (c i).length := by positivity
    rw [one_div_pow, one_div_le_one_div hpos hn'] at hi
    exact hi
  calc Real.logb 2 n ≤ Real.logb 2 ((2 : ℝ) ^ (c i).length) :=
        Real.logb_le_logb_of_le (by norm_num) hn' h2
    _ = (c i).length := by
        rw [Real.logb_pow, Real.logb_self_eq_one (by norm_num), mul_one]

/-- Entropy of the uniform distribution on `n` items is `log₂ n`. -/
lemma entropy_uniform {n : ℕ} (hn : 0 < n) :
    entropy (fun _ : Fin n => (1 / n : ℝ)) = Real.logb 2 n := by
  have hn' : (n : ℝ) ≠ 0 := by exact_mod_cast hn.ne'
  rw [entropy, Finset.sum_const, Finset.card_univ, Fintype.card_fin, nsmul_eq_mul,
    Real.negMulLog, Real.logb, one_div, Real.log_inv]
  field_simp

/-- **Average cost with equally likely orders.** If the event is equally likely to act on any of
the `n` live orders, any uniquely decodable code spends at least `log₂ n` bits on average. -/
theorem logb_le_expectedLength_uniform {n : ℕ} (hn : 0 < n) (c : Fin n → List Bool)
    (hinj : Function.Injective c)
    (hud : IsUniquelyDecodable ((Finset.univ.image c : Finset (List Bool)) : Set (List Bool))) :
    Real.logb 2 n ≤ expectedLength (fun _ => (1 / n : ℝ)) c := by
  have hn' : (n : ℝ) ≠ 0 := by exact_mod_cast hn.ne'
  rw [← entropy_uniform hn]
  refine entropy_le_expectedLength _ (fun _ => by positivity) ?_ c hinj hud
  rw [Finset.sum_const, Finset.card_univ, Fintype.card_fin, nsmul_eq_mul]
  field_simp

/-! ## The two-part recency code -/

/-- `x` written in `w` bits, least significant first. -/
def fixedBits (w x : ℕ) : List Bool := List.ofFn fun i : Fin w => x.testBit i

@[simp] lemma length_fixedBits (w x : ℕ) : (fixedBits w x).length = w := by
  simp [fixedBits]

/-- `w`-bit fixed-width binary is lossless on `[0, 2^w)`. -/
lemma fixedBits_inj {w x y : ℕ} (hx : x < 2 ^ w) (hy : y < 2 ^ w)
    (h : fixedBits w x = fixedBits w y) : x = y := by
  apply Nat.eq_of_testBit_eq
  intro i
  by_cases hi : i < w
  · have := congrFun (List.ofFn_inj.mp h) ⟨i, hi⟩
    simpa using this
  · have hw : 2 ^ w ≤ 2 ^ i := Nat.pow_le_pow_right (by norm_num) (by omega)
    rw [Nat.testBit_lt_two_pow (lt_of_lt_of_le hx hw), Nat.testBit_lt_two_pow (lt_of_lt_of_le hy hw)]

/-- **Two-part recency code.** Rank `r` (0 = newest live order) among `n` live orders, with a
window of the `k` newest: flag `false` then `r` in `⌈log₂ k⌉` bits if `r < k`, else flag `true`
then `r` in `⌈log₂ n⌉` bits. -/
def twoPartCode (n k : ℕ) (r : Fin n) : List Bool :=
  if r.val < k then false :: fixedBits (Nat.clog 2 k) r.val
  else true :: fixedBits (Nat.clog 2 n) r.val

lemma length_twoPartCode (n k : ℕ) (r : Fin n) :
    (twoPartCode n k r).length = 1 + if r.val < k then Nat.clog 2 k else Nat.clog 2 n := by
  unfold twoPartCode
  split_ifs <;> simp [Nat.add_comm]

/-- The two-part code is lossless: different ranks get different codewords. -/
theorem twoPartCode_injective (n k : ℕ) : Function.Injective (twoPartCode n k) := by
  intro r s h
  have hk : ∀ x, x < k → x < 2 ^ Nat.clog 2 k := fun x hx =>
    lt_of_lt_of_le hx (Nat.le_pow_clog (by norm_num) k)
  have hn : ∀ x, x < n → x < 2 ^ Nat.clog 2 n := fun x hx =>
    lt_of_lt_of_le hx (Nat.le_pow_clog (by norm_num) n)
  unfold twoPartCode at h
  apply Fin.ext
  split_ifs at h with hr hs hs
  · exact fixedBits_inj (hk _ hr) (hk _ hs) (List.cons.inj h).2
  · simp at h
  · simp at h
  · exact fixedBits_inj (hn _ r.isLt) (hn _ s.isLt) (List.cons.inj h).2

/-- The two-part code is prefix-free (decodable on the fly): the flag fixes the length. -/
theorem twoPartCode_prefixFree (n k : ℕ) :
    IsPrefixFree ((Finset.univ.image (twoPartCode n k) : Finset (List Bool)) : Set (List Bool)) := by
  intro u hu v hv huv
  simp only [Finset.coe_image, Finset.coe_univ, Set.image_univ, Set.mem_range] at hu hv
  obtain ⟨r, rfl⟩ := hu
  obtain ⟨s, rfl⟩ := hv
  apply huv.eq_of_length
  unfold twoPartCode at huv ⊢
  split_ifs at huv ⊢ with hr hs hs <;> simp_all [List.cons_prefix_cons]

/-- Probability that the event acts on one of the `k` newest live orders. -/
noncomputable def windowMass {n : ℕ} (p : Fin n → ℝ) (k : ℕ) : ℝ :=
  ∑ i ∈ Finset.univ.filter (fun i : Fin n => i.val < k), p i

/-- **Exact average length of the two-part code**: `1 + q ⌈log₂ k⌉ + (1 - q) ⌈log₂ n⌉` with `q`
the probability of the window. -/
theorem expectedLength_twoPartCode {n : ℕ} (k : ℕ) (p : Fin n → ℝ) (hsum : ∑ i, p i = 1) :
    expectedLength p (twoPartCode n k)
      = 1 + windowMass p k * Nat.clog 2 k + (1 - windowMass p k) * Nat.clog 2 n := by
  have hsplit := Finset.sum_filter_add_sum_filter_not Finset.univ (fun i : Fin n => i.val < k) p
  rw [hsum] at hsplit
  have hrest : ∑ i ∈ Finset.univ.filter (fun i : Fin n => ¬ i.val < k), p i
      = 1 - windowMass p k := by
    rw [windowMass]; linarith
  have hpt : ∀ i : Fin n, p i * ((twoPartCode n k i).length : ℝ)
      = p i + (if i.val < k then p i * Nat.clog 2 k else p i * Nat.clog 2 n) := by
    intro i
    rw [length_twoPartCode]
    split_ifs <;> push_cast <;> ring
  unfold expectedLength
  simp only [hpt, Finset.sum_add_distrib, Finset.sum_ite, ← Finset.sum_mul, hsum, hrest]
  rw [windowMass]
  ring

/-- **Recency upper bound.** If the event acts on one of the `k ≤ n` newest live orders with
probability at least `π`, the two-part code costs at most `1 + π ⌈log₂ k⌉ + (1 - π) ⌈log₂ n⌉`
bits on average. -/
theorem expectedLength_twoPartCode_le {n k : ℕ} (hkn : k ≤ n) (p : Fin n → ℝ)
    (hsum : ∑ i, p i = 1) {π : ℝ} (hπ : π ≤ windowMass p k) :
    expectedLength p (twoPartCode n k)
      ≤ 1 + π * Nat.clog 2 k + (1 - π) * Nat.clog 2 n := by
  rw [expectedLength_twoPartCode k p hsum]
  have hAB : (Nat.clog 2 k : ℝ) ≤ Nat.clog 2 n := by exact_mod_cast Nat.clog_mono_right 2 hkn
  nlinarith

/-- **Sandwich.** For any distribution over the `n` live orders, the entropy (a floor for every
uniquely decodable code) is at most the two-part code's average, which is at most
`1 + π ⌈log₂ k⌉ + (1 - π) ⌈log₂ n⌉`. -/
theorem entropy_le_twoPart {n k : ℕ} (hkn : k ≤ n) (p : Fin n → ℝ) (hp : ∀ i, 0 ≤ p i)
    (hsum : ∑ i, p i = 1) {π : ℝ} (hπ : π ≤ windowMass p k) :
    entropy p ≤ expectedLength p (twoPartCode n k) ∧
      expectedLength p (twoPartCode n k) ≤ 1 + π * Nat.clog 2 k + (1 - π) * Nat.clog 2 n :=
  ⟨entropy_le_expectedLength_of_prefixFree p hp hsum _ (twoPartCode_injective n k)
      (twoPartCode_prefixFree n k),
    expectedLength_twoPartCode_le hkn p hsum hπ⟩

/-- **lobpack's numbers.** With 96% of references among the 64 newest live orders (round 84b,
whole Nasdaq day) and a book of at most 8,192 live orders, the two-part code averages at most
`1 + 0.96·6 + 0.04·13 = 7.28` bits per reference. -/
theorem recency_example {n : ℕ} (h64 : 64 ≤ n) (hn : n ≤ 2 ^ 13) (p : Fin n → ℝ)
    (hsum : ∑ i, p i = 1) (hπ : (0.96 : ℝ) ≤ windowMass p 64) :
    expectedLength p (twoPartCode n 64) ≤ 7.28 := by
  have h := expectedLength_twoPartCode_le h64 p hsum hπ
  have hk : Nat.clog 2 64 = 6 := by
    rw [show (64 : ℕ) = 2 ^ 6 by norm_num, Nat.clog_pow 2 6 (by norm_num)]
  have hn' : (Nat.clog 2 n : ℝ) ≤ 13 := by
    exact_mod_cast (Nat.clog_le_iff_le_pow (by norm_num)).mpr hn
  rw [hk] at h
  push_cast at h
  nlinarith

end LobBound

#print axioms LobBound.exists_logb_le_length
#print axioms LobBound.logb_le_expectedLength_uniform
#print axioms LobBound.twoPartCode_injective
#print axioms LobBound.twoPartCode_prefixFree
#print axioms LobBound.expectedLength_twoPartCode
#print axioms LobBound.expectedLength_twoPartCode_le
#print axioms LobBound.entropy_le_twoPart
#print axioms LobBound.recency_example
