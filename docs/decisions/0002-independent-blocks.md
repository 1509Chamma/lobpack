# 0002. Price levels are stored in independent ten-minute blocks

**Status:** Accepted (December 2026)

## Context
A price-level recording is a long stream in which each update is coded against the book before it. Coding the whole stream as
one unit is slightly smaller, but then nothing can be read without reading everything before it, nothing can be decoded in
parallel, and one damaged byte affects the rest of the file.

## Decision
The stream is cut into blocks of ten minutes of receive time. Each block starts from an empty coding state, carries its own
XXH64 checksum and is listed in an index at the start of the file with its start time and row count.

## Consequences
Blocks can be encoded and decoded on several cores, a time range can be read without decoding the rest, and a damaged block is
detected on its own. The price is a small loss at each block start, while the coding tables warm up. The block length is a
writer setting, so it can change without changing the format.
