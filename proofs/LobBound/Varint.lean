import Mathlib

/-!
# Varint (LEB128-style) round trip

Model of `_var` / `_unvar` in `legacy/kraken.py`. Each whole number is written as 7-bit
groups, low group first. Every byte except the last one of a number has the high bit
(128) set; the last byte of each number is below 128.

Modelling notes (differences from the Python):
* Python works on `uint64`, and `_unvar` reads at most 10 groups; here numbers are
  unbounded natural numbers, so the Lean model is the idealised codec. For every value
  below `2^64` the byte streams agree.
* `_unvar` is told how many numbers to expect (`n`) and checks that the stream ends on a
  terminating byte. `varDecode` instead decodes until the bytes run out and fails
  (`none`) if the stream stops in the middle of a number. The count check is then a
  `length` comparison on the result.
* A continuation byte contributes `b % 128` (Python: `b & 127`).
-/

namespace LobBound.Varint

/-- Bytes of one number: 7-bit groups, low first, 128 added to every byte but the last. -/
def encNum (x : ℕ) : List ℕ :=
  if x < 128 then [x] else (x % 128 + 128) :: encNum (x / 128)
termination_by x
decreasing_by omega

/-- Encode a list of numbers: the byte groups of each number, back to back. -/
def varEncode : List ℕ → List ℕ
  | [] => []
  | x :: xs => encNum x ++ varEncode xs

/-- Decoder state machine: `acc` is the part of the current number read so far and
`m = 128 ^ (groups read)` is the weight of the next group. `m = 1` means no number is
half-read. -/
def varDecodeAux : List ℕ → ℕ → ℕ → Option (List ℕ)
  | [], _, m => if m = 1 then some [] else none
  | b :: rest, acc, m =>
    if b < 128 then (varDecodeAux rest 0 1).map ((acc + b * m) :: ·)
    else varDecodeAux rest (acc + (b % 128) * m) (m * 128)

/-- Decode a byte stream back into numbers; `none` if it ends mid-number. -/
def varDecode (bs : List ℕ) : Option (List ℕ) := varDecodeAux bs 0 1

/-- Key lemma: reading the bytes of one number `x`, starting from any decoder state
`(acc, m)` with `m > 0`, adds `x * m` to the accumulator and then carries on with `rest`. -/
theorem varDecodeAux_encNum (x : ℕ) :
    ∀ (rest : List ℕ) (acc m : ℕ), 0 < m →
      varDecodeAux (encNum x ++ rest) acc m =
        (varDecodeAux rest 0 1).map ((acc + x * m) :: ·) := by
  induction x using Nat.strong_induction_on with
  | _ x ih =>
    intro rest acc m hm
    rw [encNum]
    split_ifs with hx
    · simp [varDecodeAux, hx]
    · have h1 : ¬ (x % 128 + 128 < 128) := by omega
      have h2 : (x % 128 + 128) % 128 = x % 128 := by omega
      simp only [List.cons_append, varDecodeAux, h1, ite_false, h2]
      rw [ih (x / 128) (by omega) rest _ _ (by positivity)]
      have key : acc + x % 128 * m + x / 128 * (m * 128) = acc + x * m := by
        have hx := Nat.mod_add_div x 128
        calc acc + x % 128 * m + x / 128 * (m * 128)
            = acc + (x % 128 + 128 * (x / 128)) * m := by ring
          _ = acc + x * m := by rw [hx]
      rw [key]

/-- **Varint round trip.** For every finite list `xs` of natural numbers (no size limit),
decoding the varint bytes of `xs` gives back exactly `xs`. Assumes nothing else. -/
theorem varDecode_varEncode (xs : List ℕ) : varDecode (varEncode xs) = some xs := by
  unfold varDecode
  induction xs with
  | nil => simp [varEncode, varDecodeAux]
  | cons x xs ih =>
    rw [varEncode, varDecodeAux_encNum x _ 0 1 Nat.one_pos, ih]
    simp

/-- Every byte of one number's encoding fits in a byte. -/
theorem encNum_lt_256 (x : ℕ) : ∀ b ∈ encNum x, b < 256 := by
  induction x using Nat.strong_induction_on with
  | _ x ih =>
    intro b hb
    rw [encNum] at hb
    split_ifs at hb with hx
    · simp at hb; omega
    · simp only [List.mem_cons] at hb
      rcases hb with hb | hb
      · omega
      · exact ih (x / 128) (by omega) b hb

/-- **Byte range.** Every element of `varEncode xs` is a valid byte (below 256), for every
list `xs`. Assumes nothing. -/
theorem varEncode_lt_256 (xs : List ℕ) : ∀ b ∈ varEncode xs, b < 256 := by
  induction xs with
  | nil => simp [varEncode]
  | cons x xs ih =>
    intro b hb
    rw [varEncode, List.mem_append] at hb
    rcases hb with hb | hb
    · exact encNum_lt_256 x b hb
    · exact ih b hb

/-! ### Small examples (compare with Python `list(_var([...]))`) -/

#eval varEncode [0]            -- [0]
#eval varEncode [127]          -- [127]
#eval varEncode [128]          -- [128, 1]
#eval varEncode [300]          -- [172, 2]
#eval varEncode [2 ^ 62]       -- [128, 128, 128, 128, 128, 128, 128, 128, 64]
#eval varEncode [0, 127, 128, 2 ^ 62]
#eval varDecode (varEncode [0, 127, 128, 2 ^ 62])   -- some [0, 127, 128, 4611686018427387904]
#eval varDecode [128]          -- none (stream stops mid-number)

end LobBound.Varint

#print axioms LobBound.Varint.varDecode_varEncode
#print axioms LobBound.Varint.varEncode_lt_256
