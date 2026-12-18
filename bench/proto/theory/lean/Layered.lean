import Mathlib

/-!
# Naming an order among the doomed ones (layered checkpoints, round T1)

A delete names its order by its index among the live orders (newest first). If the decoder already knows, from the
checkpoint at the end of the segment, which live orders survive the segment, an order that is removed inside the segment
is one of the *doomed* orders (those that do not survive), and it can be named by its index in the doomed sublist.

* `doomedDecode_doomedEncode`: the decoder recovers the order exactly.
* `doomedIdx_le`: the index among the doomed is never larger than the index among all live orders, so any code whose
  length does not decrease with the index spends no more bits.
* `doomedIdx_lt_card`: the index is below the number of doomed orders (the alphabet the decoder must allow).
-/

namespace LobBound.Layered

variable {α : Type*} [DecidableEq α]

/-- Index of `x` among the live orders that satisfy `doomed` (newest first). -/
def doomedIdx (doomed : α → Bool) (live : List α) (x : α) : ℕ := (live.filter doomed).idxOf x

/-- Decoder: the `i`-th doomed live order, if any. -/
def doomedDecode (doomed : α → Bool) (live : List α) (i : ℕ) : Option α := (live.filter doomed)[i]?

theorem doomedDecode_doomedEncode (doomed : α → Bool) (live : List α) (x : α)
    (hx : x ∈ live) (hd : doomed x = true) :
    doomedDecode doomed live (doomedIdx doomed live x) = some x := by
  unfold doomedDecode doomedIdx
  have hmem : x ∈ live.filter doomed := List.mem_filter.mpr ⟨hx, hd⟩
  rw [List.getElem?_eq_getElem (List.idxOf_lt_length_iff.mpr hmem)]
  simp [List.getElem_idxOf]

theorem doomedIdx_lt_card (doomed : α → Bool) (live : List α) (x : α)
    (hx : x ∈ live) (hd : doomed x = true) :
    doomedIdx doomed live x < (live.filter doomed).length :=
  List.idxOf_lt_length_iff.mpr (List.mem_filter.mpr ⟨hx, hd⟩)

theorem doomedIdx_le (doomed : α → Bool) (live : List α) (x : α) (hd : doomed x = true) :
    doomedIdx doomed live x ≤ live.idxOf x := by
  unfold doomedIdx
  induction live with
  | nil => simp
  | cons y ys ih =>
    by_cases hy : y = x
    · subst hy; simp [hd]
    · by_cases hdy : doomed y = true
      · simp [hdy, List.idxOf_cons_ne _ hy]; exact ih
      · simp [hdy, List.idxOf_cons_ne _ hy]; omega

/-- A code whose length is monotone in the index spends no more bits on the doomed index. -/
theorem codeLength_doomed_le (len : ℕ → ℕ) (hmono : Monotone len) (doomed : α → Bool) (live : List α) (x : α)
    (hd : doomed x = true) :
    len (doomedIdx doomed live x) ≤ len (live.idxOf x) :=
  hmono (doomedIdx_le doomed live x hd)

/-- Surviving adds take their fields from the checkpoint in arrival order: the decoder pops the next entry each time an
add is flagged as surviving. Round trip for the list of flagged adds. -/
def takeSurvivors {β : Type*} : List Bool → List β → Option (List (Option β))
  | [], rest => if rest = [] then some [] else none
  | false :: fs, rest => (takeSurvivors fs rest).map (none :: ·)
  | true :: _, [] => none
  | true :: fs, e :: rest => (takeSurvivors fs rest).map (some e :: ·)

theorem takeSurvivors_spec {β : Type*} (xs : List (Option β)) :
    takeSurvivors (xs.map Option.isSome) (xs.filterMap id) = some xs := by
  induction xs with
  | nil => simp [takeSurvivors]
  | cons a as ih =>
    cases a with
    | none => simp [takeSurvivors]; simpa using ih
    | some b => simp [takeSurvivors]; simpa using ih

end LobBound.Layered
