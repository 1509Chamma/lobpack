# 0005. The project is called lobpack and files end in `.lobpack`

**Status:** Superseded by [0010](0010-carnet.md) (December 2026)

## Context
The project began as "obf" (order book format). That name is already used on PyPI by an obfuscation tool, and "obf" reads as
obfuscation.

## Decision
The project, the Python package and the command are called **lobpack**: "LOB" is the common abbreviation for a limit order
book, and the name says what the tool does. The suggested file extension is `.lobpack`, in line with `.parquet` and `.arrow`.
The markers inside files (`OBF6` and the section tags) are unchanged.

## Consequences
`pip install lobpack` and `import lobpack`. Every file written before the rename still reads, because readers go by the markers
inside a file, never by its name. The internal module `lobpack.obf6` keeps its name because it is named after its block format.
