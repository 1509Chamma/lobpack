import Mathlib

/-!
# Source coding lower bound (Shannon's noiseless coding theorem, converse half)

For a probability distribution `p` on `n` symbols and a binary code `c`, the expected code
length is at least the Shannon entropy (in bits), provided the code is uniquely decodable.
The proof is Gibbs' inequality (via `log x ≤ x - 1`) combined with Mathlib's Kraft–McMillan
inequality.
-/

open InformationTheory

namespace LobBound

/-- Shannon entropy of `p`, in bits: `H(p) = ∑ᵢ -pᵢ log₂ pᵢ`. -/
noncomputable def entropy {n : ℕ} (p : Fin n → ℝ) : ℝ :=
  ∑ i, Real.negMulLog (p i) / Real.log 2

/-- Expected length, in bits, of the binary code `c` under the distribution `p`. -/
noncomputable def expectedLength {n : ℕ} (p : Fin n → ℝ) (c : Fin n → List Bool) : ℝ :=
  ∑ i, p i * (c i).length

/-- Per-symbol Gibbs inequality: with `q = 2^(-ℓ)`,
`-p log₂ p ≤ p ℓ + (q - p) / ln 2` for every `p ≥ 0`. -/
lemma negMulLog_div_log_two_le {p : ℝ} (hp : 0 ≤ p) (ℓ : ℕ) :
    Real.negMulLog p / Real.log 2 ≤ p * ℓ + ((1 / 2 : ℝ) ^ ℓ - p) / Real.log 2 := by
  have hl2 : 0 < Real.log 2 := Real.log_pos (by norm_num)
  have hq : 0 < (1 / 2 : ℝ) ^ ℓ := by positivity
  -- reduce to an inequality without division
  have key : Real.negMulLog p ≤ p * ℓ * Real.log 2 + ((1 / 2 : ℝ) ^ ℓ - p) := by
    rcases hp.eq_or_lt with h0 | hpos
    · subst h0; simp
    · have hlog := Real.log_le_sub_one_of_pos (div_pos hq hpos)
      have hlq : Real.log ((1 / 2 : ℝ) ^ ℓ) = -(ℓ * Real.log 2) := by
        rw [Real.log_pow, one_div, Real.log_inv]; ring
      rw [Real.log_div hq.ne' hpos.ne', hlq] at hlog
      have hmul := mul_le_mul_of_nonneg_left hlog hpos.le
      have hsimp : p * ((1 / 2 : ℝ) ^ ℓ / p - 1) = (1 / 2 : ℝ) ^ ℓ - p := by
        field_simp
      rw [hsimp] at hmul
      rw [Real.negMulLog]
      nlinarith [hmul]
  have : p * ℓ + ((1 / 2 : ℝ) ^ ℓ - p) / Real.log 2
      = (p * ℓ * Real.log 2 + ((1 / 2 : ℝ) ^ ℓ - p)) / Real.log 2 := by
    field_simp
  rw [this]
  exact div_le_div_of_nonneg_right key hl2.le

/-- Entropy bound from any Kraft-type inequality `∑ᵢ 2^(-ℓᵢ) ≤ 1`. -/
theorem entropy_le_expectedLength_of_kraft {n : ℕ} (p : Fin n → ℝ)
    (hp : ∀ i, 0 ≤ p i) (hsum : ∑ i, p i = 1) (c : Fin n → List Bool)
    (hkraft : ∑ i, (1 / 2 : ℝ) ^ (c i).length ≤ 1) :
    entropy p ≤ expectedLength p c := by
  have hl2 : 0 < Real.log 2 := Real.log_pos (by norm_num)
  have h1 : entropy p ≤ ∑ i, (p i * (c i).length
      + ((1 / 2 : ℝ) ^ (c i).length - p i) / Real.log 2) :=
    Finset.sum_le_sum fun i _ => negMulLog_div_log_two_le (hp i) _
  rw [Finset.sum_add_distrib, ← Finset.sum_div, Finset.sum_sub_distrib, hsum] at h1
  have h2 : (∑ i, (1 / 2 : ℝ) ^ (c i).length - 1) / Real.log 2 ≤ 0 :=
    div_nonpos_of_nonpos_of_nonneg (by linarith) hl2.le
  unfold expectedLength
  linarith

/-- **Source coding lower bound (uniquely decodable codes).**

Let `p` be a probability distribution on `n` symbols (`pᵢ ≥ 0`, `∑ pᵢ = 1`) and let `c` assign
each symbol a binary codeword. If distinct symbols get distinct codewords and the set of
codewords is uniquely decodable (any concatenation of codewords can be split back into
codewords in only one way, which is exactly what a lossless streaming format needs), then
the expected number of bits per symbol is at least the Shannon entropy `H(p)` in bits.

Assumptions: the symbol distribution `p` is known and fixed, symbols are coded one at a
time by a fixed code (no blocking or context), and the code is injective and uniquely
decodable. Nothing else about the code is assumed. -/
theorem entropy_le_expectedLength {n : ℕ} (p : Fin n → ℝ)
    (hp : ∀ i, 0 ≤ p i) (hsum : ∑ i, p i = 1) (c : Fin n → List Bool)
    (hinj : Function.Injective c)
    (hud : IsUniquelyDecodable ((Finset.univ.image c : Finset (List Bool)) : Set (List Bool))) :
    entropy p ≤ expectedLength p c := by
  classical
  refine entropy_le_expectedLength_of_kraft p hp hsum c ?_
  have hk := hud.finsetSum_one_div_card_pow_length_le_one
  rw [Finset.sum_image (fun x _ y _ hxy => hinj hxy)] at hk
  simpa [Fintype.card_bool] using hk

/-- **Source coding lower bound (prefix-free codes).**

Same conclusion as `entropy_le_expectedLength`, for codes where no codeword is a prefix of
another (the usual "instantaneous" codes, decodable on the fly). Assumptions: `p` is a
probability distribution, `c` is injective, and its set of codewords is prefix-free. -/
theorem entropy_le_expectedLength_of_prefixFree {n : ℕ} (p : Fin n → ℝ)
    (hp : ∀ i, 0 ≤ p i) (hsum : ∑ i, p i = 1) (c : Fin n → List Bool)
    (hinj : Function.Injective c)
    (hpf : IsPrefixFree ((Finset.univ.image c : Finset (List Bool)) : Set (List Bool))) :
    entropy p ≤ expectedLength p c := by
  classical
  refine entropy_le_expectedLength_of_kraft p hp hsum c ?_
  have hk := hpf.finsetSum_one_div_card_pow_length_le_one
  rw [Finset.sum_image (fun x _ y _ hxy => hinj hxy)] at hk
  simpa [Fintype.card_bool] using hk

end LobBound

#print axioms LobBound.entropy_le_expectedLength
#print axioms LobBound.entropy_le_expectedLength_of_prefixFree
