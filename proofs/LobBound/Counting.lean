import Mathlib

/-!
# Counting lower bound for lossless encodings

A model-free worst-case bound: any lossless (injective) binary encoding of a set of `N`
possible inputs must spend at least `⌊log₂ N⌋` bits on some input.
-/

namespace LobBound

/-- There are fewer than `2 ^ k` binary strings of length strictly less than `k`
(there are exactly `2 ^ k - 1`). -/
lemma sum_two_pow_lt (k : ℕ) : ∑ i ∈ Finset.range k, 2 ^ i < 2 ^ k := by
  induction k with
  | zero => simp
  | succ k ih => rw [Finset.sum_range_succ, pow_succ]; omega

/-- **Counting lower bound (pigeonhole).**

Let `M` be any finite set of `N ≥ 1` possible messages (for example, every order-book
state or every chunk a file format might have to store), and let `e` be any lossless
binary encoding of them, i.e. an injective map from messages to bit strings. Then at least
one message is encoded with at least `⌊log₂ N⌋` bits.

Assumptions: only that `M` is finite and nonempty and that `e` is injective (two different
messages never get the same bit string). No probability model, no prefix-freeness and no
particular format is assumed, so this applies to every lossless format, compressed or not. -/
theorem exists_length_ge_log_of_injective {M : Type*} [Fintype M] (N : ℕ)
    (hN : Fintype.card M = N) (hN1 : 1 ≤ N) (e : M → List Bool)
    (he : Function.Injective e) :
    ∃ m : M, Nat.log 2 N ≤ (e m).length := by
  classical
  by_contra hcon
  push Not at hcon
  set k := Nat.log 2 N with hk
  -- the image of `e` has `N` elements
  set T : Finset (List Bool) := Finset.univ.image e with hT
  have hTcard : T.card = N := by
    rw [hT, Finset.card_image_of_injective _ he, Finset.card_univ, hN]
  -- every codeword has length `< k`
  have hmaps : Set.MapsTo List.length (T : Set (List Bool)) (Finset.range k : Set ℕ) := by
    intro w hw
    simp only [hT, Finset.coe_image, Finset.coe_univ, Set.image_univ, Set.mem_range] at hw
    obtain ⟨m, rfl⟩ := hw
    simpa using hcon m
  -- so `N = |T| ≤ ∑_{s<k} 2^s < 2^k ≤ N`, a contradiction
  have h1 : T.card ≤ ∑ s ∈ Finset.range k, 2 ^ s := by
    rw [Finset.card_eq_sum_card_fiberwise hmaps]
    refine Finset.sum_le_sum fun s _ => ?_
    have := Finset.card_filter_length_eq_le (α := Bool) (T := T) (s := s)
    simpa [Fintype.card_bool] using this
  have h2 := sum_two_pow_lt k
  have h3 : 2 ^ k ≤ N := Nat.pow_log_le_self 2 (by omega)
  omega

end LobBound

#print axioms LobBound.exists_length_ge_log_of_injective
