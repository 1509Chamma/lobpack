# 0010. The project is called Carnet and files end in `.carnet`

**Status:** Accepted (December 2026). Supersedes [0005](0005-name-and-extension.md).

## Context
"lobpack" says what the tool does, but only to someone who knows the abbreviation, and it is hard to say and to remember. Formats that
people talk about have one word that is easy to say: Parquet, Arrow, Aura. Nothing had been released yet, so changing the name was cheap.

## Decision
The project is called **Carnet**, said "car-nay". It is the French word for a notebook, and traders in France call the order book the
*carnet d'ordres*. The Python package and the command are `carnet`, files end in `.carnet`, and environment variables start with
`CARNET_`. The name was free on PyPI and crates.io.

The package's own number coder, which used to carry the name of the project, is now called `builtin`, so that no part of a file depends
on what the project is called.

## Consequences
`pip install carnet` and `import carnet`. Every file written before still reads, because readers go by the markers inside a file, never by
its name. The markers (`OBF6` and the section tags), the module `obf6` and the short prefix `lp_` in the C code stay for now. The C code
gets its final names together with the C interface.

Results and prototypes under `bench/` that were made before the change say lobpack or obf. They are records and are not edited.

Other things are called Carnet too, among them a card network in Mexico and a notes app. In a search, "carnet order book" finds this one.
