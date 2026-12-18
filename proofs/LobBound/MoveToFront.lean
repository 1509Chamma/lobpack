import Mathlib

/-!
# Move-to-front round trip

Model of `_mtf_enc` / `_mtf_dec` in `legacy/kraken.py`. A recency list `lst` holds recently
seen distinct values, most recent first. For each value `x`:
* if `x` is in `lst` at index `i`, emit reference `i + 1` and remove it from there;
* otherwise emit reference `0`, append `x` to the miss list and cut `lst` to its first
  `size - 1` entries;
then put `x` at the front. The decoder replays the same list operations.

Modelling notes (differences from the Python):
* Python's `del lst[size-1:]` with `size = 0` is `del lst[-1:]` (drops the last element),
  whereas `List.take (0 - 1)` keeps nothing. The model therefore matches Python for
  `size ≥ 1` (the code uses `size = 4096`). The round trip theorem holds for every `size`,
  because the decoder mirrors whatever cut the encoder makes.
* Python's decoder walks the miss list with an index `j` and finally checks `j == len(miss)`;
  here the miss list is consumed from the front and must be empty at the end. Same checks.
* Python raises `ValueError`; the Lean decoder returns `none`.
-/

namespace LobBound.MoveToFront

/-- Encoder from a given recency list: returns `(refs, misses)`. -/
def mtfEncAux (size : ℕ) : List ℕ → List ℕ → List ℕ × List ℕ
  | _, [] => ([], [])
  | lst, x :: xs =>
    if x ∈ lst then
      let i := lst.idxOf x
      let r := mtfEncAux size (x :: lst.eraseIdx i) xs
      ((i + 1) :: r.1, r.2)
    else
      let r := mtfEncAux size (x :: lst.take (size - 1)) xs
      (0 :: r.1, x :: r.2)

/-- `_mtf_enc(q, size)`: start from an empty recency list. -/
def mtfEncode (size : ℕ) (q : List ℕ) : List ℕ × List ℕ := mtfEncAux size [] q

/-- Decoder from a given recency list; `none` on a damaged stream (reference past the end
of the list, too few misses, or misses left over). -/
def mtfDecAux (size : ℕ) : List ℕ → List ℕ → List ℕ → Option (List ℕ)
  | _, [], miss => if miss = [] then some [] else none
  | lst, r :: refs, miss =>
    if r = 0 then
      match miss with
      | [] => none
      | x :: miss' => (mtfDecAux size (x :: lst.take (size - 1)) refs miss').map (x :: ·)
    else if h : r - 1 < lst.length then
      let x := lst[r - 1]
      (mtfDecAux size (x :: lst.eraseIdx (r - 1)) refs miss).map (x :: ·)
    else none

/-- `_mtf_dec(ref, miss, size)`, taking the encoder's output pair. -/
def mtfDecode (size : ℕ) (p : List ℕ × List ℕ) : Option (List ℕ) := mtfDecAux size [] p.1 p.2

/-- Generalised invariant: if encoder and decoder start from the same recency list, the
decoder rebuilds the input. -/
theorem mtfDecAux_mtfEncAux (size : ℕ) (q : List ℕ) :
    ∀ lst : List ℕ,
      mtfDecAux size lst (mtfEncAux size lst q).1 (mtfEncAux size lst q).2 = some q := by
  induction q with
  | nil => intro lst; simp [mtfEncAux, mtfDecAux]
  | cons x xs ih =>
    intro lst
    by_cases hx : x ∈ lst
    · have hi : lst.idxOf x < lst.length := List.idxOf_lt_length_iff.mpr hx
      have hget : lst[lst.idxOf x] = x := List.getElem_idxOf hi
      simp only [mtfEncAux, hx, ite_true]
      simp only [mtfDecAux, Nat.add_one_ne_zero, ite_false, Nat.add_sub_cancel, hi,
        hget, ih]
      rfl
    · simp only [mtfEncAux, hx, ite_false]
      simp only [mtfDecAux, ite_true, ih]
      rfl

/-- **Move-to-front round trip.** For every recency-list size `size` and every finite list
`q` of natural numbers, decoding the `(refs, misses)` pair produced by `mtfEncode size q`
returns exactly `q`. No assumption on `size` is needed for the Lean model (the Python
code agrees with the model when `size ≥ 1`, see the module notes). -/
theorem mtfDecode_mtfEncode (size : ℕ) (q : List ℕ) :
    mtfDecode size (mtfEncode size q) = some q :=
  mtfDecAux_mtfEncAux size q []

/-- The form asked for: the same statement under the Python-matching hypothesis `size ≥ 1`. -/
theorem mtfDecode_mtfEncode_of_pos (size : ℕ) (_hsize : 1 ≤ size) (q : List ℕ) :
    mtfDecode size (mtfEncode size q) = some q :=
  mtfDecode_mtfEncode size q

/-! ### Small examples (compare with Python `_mtf_enc(q, size)`) -/

#eval mtfEncode 4096 [0, 127, 128, 2 ^ 62]          -- ([0, 0, 0, 0], [0, 127, 128, 2^62])
#eval mtfEncode 4096 [5, 5, 7, 5, 7, 7, 9, 5]       -- ([0, 1, 0, 2, 2, 1, 0, 3], [5, 7, 9])
#eval mtfEncode 2 [1, 2, 3, 2, 1]                   -- ([0, 0, 0, 2, 0], [1, 2, 3, 1])
#eval mtfDecode 2 (mtfEncode 2 [1, 2, 3, 2, 1])     -- some [1, 2, 3, 2, 1]
#eval mtfDecode 4096 ([1], [])                      -- none (reference past the list)

end LobBound.MoveToFront

#print axioms LobBound.MoveToFront.mtfDecode_mtfEncode
