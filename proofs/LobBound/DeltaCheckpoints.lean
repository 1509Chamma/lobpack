import Mathlib

/-!
# Delta checkpoints: when a survivor bitmap plus new orders beats a full checkpoint

A checkpoint of the per-order layout is the set of live orders. A *full* checkpoint stores every
live order of the new state `L₂` in full, at `b` bits each. A *delta* checkpoint against the
previous state `L₁` stores one bit per order of `L₁` (does it survive into `L₂`?) and then the
orders of `L₂` that were not live in `L₁` in full. Orders cannot come back once gone, and a
surviving order keeps its price, so `L₂` is exactly `(L₁ ∩ L₂) ∪ (L₂ \ L₁)` and this is lossless.

Model of round 80's survivor-bitmap delta (`bench/results/r80_checkpoint_spacing.txt`) and of
round 84b's estimate (1 bit per previous live order + 35 bits per new one). Not modelled: changed
sizes of survivors and the gap-list alternative to the bitmap used by round 87.

Results:
* `deltaCost_le_fullCost_iff`: a delta is no larger than a full checkpoint exactly when
  `|L₁| ≤ b · |L₁ ∩ L₂|`, i.e. when more than one order in `b` survives;
* `fullCost_sub_deltaCost`: the exact saving is `b · |L₁ ∩ L₂| - |L₁|` bits;
* `deltaCost_eq_base_add`: delta = `|L₁|` + (1 - fraction of `L₂` already live) × full;
* `chainCost_le_allFullCost`, `allFullCost_sub_chainCost`: a chain of deltas between consecutive
  states (after one full checkpoint) costs no more than full checkpoints throughout whenever
  each step keeps at least a `1/b` share of its orders, with the exact saving as a sum.
-/

namespace LobBound

variable {α : Type*} [DecidableEq α]

/-- A full checkpoint of the live set `L`: `b` bits per live order. -/
def fullCost (b : ℕ) (L : Finset α) : ℕ := b * L.card

/-- A delta checkpoint from `L₁` to `L₂`: a survivor bitmap over `L₁` (one bit per order) plus
the new orders `L₂ \ L₁` in full. -/
def deltaCost (b : ℕ) (L₁ L₂ : Finset α) : ℕ := L₁.card + b * (L₂ \ L₁).card

/-- The new state splits into new orders and survivors. -/
lemma card_new_add_card_survivors (L₁ L₂ : Finset α) :
    (L₂ \ L₁).card + (L₁ ∩ L₂).card = L₂.card := by
  rw [Finset.inter_comm]; exact Finset.card_sdiff_add_card_inter L₂ L₁

lemma fullCost_eq (b : ℕ) (L₁ L₂ : Finset α) :
    fullCost b L₂ = b * (L₂ \ L₁).card + b * (L₁ ∩ L₂).card := by
  rw [fullCost, ← card_new_add_card_survivors L₁ L₂, mul_add]

/-- **When a delta pays.** The delta is no larger than the full checkpoint exactly when
`|L₁| ≤ b · |L₁ ∩ L₂|`. -/
theorem deltaCost_le_fullCost_iff (b : ℕ) (L₁ L₂ : Finset α) :
    deltaCost b L₁ L₂ ≤ fullCost b L₂ ↔ L₁.card ≤ b * (L₁ ∩ L₂).card := by
  rw [fullCost_eq b L₁ L₂, deltaCost]
  omega

/-- Strict version: the delta is strictly smaller exactly when `|L₁| < b · |L₁ ∩ L₂|`. -/
theorem deltaCost_lt_fullCost_iff (b : ℕ) (L₁ L₂ : Finset α) :
    deltaCost b L₁ L₂ < fullCost b L₂ ↔ L₁.card < b * (L₁ ∩ L₂).card := by
  rw [fullCost_eq b L₁ L₂, deltaCost]
  omega

/-- **Exact saving** of a delta over a full checkpoint, in bits (may be negative). -/
theorem fullCost_sub_deltaCost (b : ℕ) (L₁ L₂ : Finset α) :
    (fullCost b L₂ : ℤ) - deltaCost b L₁ L₂ = b * (L₁ ∩ L₂).card - L₁.card := by
  rw [fullCost_eq b L₁ L₂, deltaCost]
  push_cast
  ring

/-- The survival condition as a fraction: for `b > 0` and a nonempty `L₁`,
`|L₁| ≤ b · |L₁ ∩ L₂|` says that the share of `L₁` that survives is at least `1/b`. -/
lemma survival_iff (b : ℕ) (hb : 0 < b) (L₁ L₂ : Finset α) (hL : L₁.Nonempty) :
    (1 : ℚ) / b ≤ ((L₁ ∩ L₂).card : ℚ) / L₁.card ↔ L₁.card ≤ b * (L₁ ∩ L₂).card := by
  have hb' : (0 : ℚ) < b := by exact_mod_cast hb
  have hL' : (0 : ℚ) < L₁.card := by exact_mod_cast hL.card_pos
  rw [div_le_div_iff₀ hb' hL', one_mul, mul_comm]
  exact_mod_cast Iff.rfl

/-- **Delta as a share of a full checkpoint.** With `σ = |L₁ ∩ L₂| / |L₂|` the share of the new
state that was already live, `delta = |L₁| + (1 - σ) · full`. This is round 80's
"delta ≤ (1 - survival) · full + L_base", and it holds with equality. -/
theorem deltaCost_eq_base_add (b : ℕ) (L₁ L₂ : Finset α) (hL : L₂.Nonempty) :
    (deltaCost b L₁ L₂ : ℚ)
      = L₁.card + (1 - ((L₁ ∩ L₂).card : ℚ) / L₂.card) * fullCost b L₂ := by
  have hL' : (L₂.card : ℚ) ≠ 0 := by exact_mod_cast hL.card_pos.ne'
  have hsplit : ((L₂ \ L₁).card : ℚ) + (L₁ ∩ L₂).card = L₂.card := by
    exact_mod_cast card_new_add_card_survivors L₁ L₂
  have hkey : ((L₁ ∩ L₂).card : ℚ) / L₂.card * ((b : ℚ) * L₂.card)
      = (b : ℚ) * (L₁ ∩ L₂).card := by
    field_simp
  rw [deltaCost, fullCost]
  push_cast
  rw [sub_mul, one_mul, hkey]
  linear_combination (b : ℚ) * hsplit

/-- A chain over the states `L 0, …, L m`: one full checkpoint of `L 0`, then a delta from each
state to the next. -/
def chainCost (b : ℕ) (L : ℕ → Finset α) (m : ℕ) : ℕ :=
  fullCost b (L 0) + ∑ i ∈ Finset.range m, deltaCost b (L i) (L (i + 1))

/-- Full checkpoints of every state `L 0, …, L m`. -/
def allFullCost (b : ℕ) (L : ℕ → Finset α) (m : ℕ) : ℕ :=
  ∑ i ∈ Finset.range (m + 1), fullCost b (L i)

/-- **Exact saving of a chain**: the sum of the per-step savings. -/
theorem allFullCost_sub_chainCost (b : ℕ) (L : ℕ → Finset α) (m : ℕ) :
    (allFullCost b L m : ℤ) - chainCost b L m
      = ∑ i ∈ Finset.range m, ((b : ℤ) * (L i ∩ L (i + 1)).card - (L i).card) := by
  induction m with
  | zero => simp [allFullCost, chainCost]
  | succ m ih =>
    have hstep := fullCost_sub_deltaCost b (L m) (L (m + 1))
    simp only [allFullCost, chainCost, Finset.sum_range_succ] at ih ⊢
    push_cast at ih hstep ⊢
    linarith

/-- **A chain of deltas beats full checkpoints** whenever every step satisfies the
one-delta condition `|L i| ≤ b · |L i ∩ L (i+1)|`. -/
theorem chainCost_le_allFullCost (b : ℕ) (L : ℕ → Finset α) (m : ℕ)
    (h : ∀ i < m, (L i).card ≤ b * (L i ∩ L (i + 1)).card) :
    chainCost b L m ≤ allFullCost b L m := by
  have hsum : (0 : ℤ) ≤ ∑ i ∈ Finset.range m, ((b : ℤ) * (L i ∩ L (i + 1)).card - (L i).card) :=
    Finset.sum_nonneg fun i hi => by
      have := h i (Finset.mem_range.mp hi)
      have : ((L i).card : ℤ) ≤ b * (L i ∩ L (i + 1)).card := by exact_mod_cast this
      linarith
  have := allFullCost_sub_chainCost b L m
  omega

/-- **Clean sufficient condition (survival above `1/b`).** If at every step at least a `1/b`
share of the live orders survive to the next state (`b` = bits per order in full; for lobpack
`b ≈ 35`, so 2.9%), the chain of deltas costs no more than a full checkpoint at every state. -/
theorem chainCost_le_allFullCost_of_survival (b : ℕ) (hb : 0 < b) (L : ℕ → Finset α) (m : ℕ)
    (h : ∀ i < m, (L i).Nonempty →
      (1 : ℚ) / b ≤ ((L i ∩ L (i + 1)).card : ℚ) / (L i).card) :
    chainCost b L m ≤ allFullCost b L m := by
  refine chainCost_le_allFullCost b L m fun i hi => ?_
  rcases (L i).eq_empty_or_nonempty with he | hne
  · simp [he]
  · exact (survival_iff b hb (L i) (L (i + 1)) hne).mp (h i hi hne)

/-- Strict version: if every step satisfies the condition and one step beats it strictly, the
chain is strictly smaller. -/
theorem chainCost_lt_allFullCost (b : ℕ) (L : ℕ → Finset α) (m : ℕ)
    (h : ∀ i < m, (L i).card ≤ b * (L i ∩ L (i + 1)).card)
    (j : ℕ) (hj : j < m) (hjs : (L j).card < b * (L j ∩ L (j + 1)).card) :
    chainCost b L m < allFullCost b L m := by
  have hsum : (0 : ℤ) < ∑ i ∈ Finset.range m, ((b : ℤ) * (L i ∩ L (i + 1)).card - (L i).card) := by
    refine Finset.sum_pos' ?_ ?_
    · intro i hi
      have := h i (Finset.mem_range.mp hi)
      have : ((L i).card : ℤ) ≤ b * (L i ∩ L (i + 1)).card := by exact_mod_cast this
      linarith
    · refine ⟨j, Finset.mem_range.mpr hj, ?_⟩
      have : ((L j).card : ℤ) < b * (L j ∩ L (j + 1)).card := by exact_mod_cast hjs
      linarith
  have := allFullCost_sub_chainCost b L m
  omega

end LobBound

#print axioms LobBound.deltaCost_le_fullCost_iff
#print axioms LobBound.deltaCost_lt_fullCost_iff
#print axioms LobBound.fullCost_sub_deltaCost
#print axioms LobBound.survival_iff
#print axioms LobBound.deltaCost_eq_base_add
#print axioms LobBound.allFullCost_sub_chainCost
#print axioms LobBound.chainCost_le_allFullCost
#print axioms LobBound.chainCost_le_allFullCost_of_survival
#print axioms LobBound.chainCost_lt_allFullCost
