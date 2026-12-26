# Recording raw feeds

If you record an exchange's websocket feed yourself, the recording is the most valuable thing you have: everything else can be
rebuilt from it. Carnet can archive such recordings exactly, byte for byte, in about half the space that zstd gives on the same
JSON lines, and load them as numpy arrays without making text first.

## On the command line

```bash
carnet pack 10.jsonl.zst                  # writes 10.carnet and checks that it unpacks to the same text
carnet unpack 10.carnet                   # writes 10.jsonl (or -o NAME.jsonl.zst)
carnet info 10.carnet                     # venue, symbol, time range, counts, blocks and bytes per section
carnet pack-dir recordings/ packed/       # every recording under a folder, same layout
carnet unpack-dir packed/ restored/       # and back, as .jsonl.zst (or .jsonl with --plain)
carnet venues                             # the venues this installation knows
```

`python -m carnet` does the same. Recordings may be plain JSON lines or zstd-compressed. The command line gives packed
recordings the ending `.carnet`. Files that end in `.obf6`, from before the project had this name, unpack as they did.

Carnet is careful with recordings:

- `pack` unpacks what it made and compares it with the original before it writes anything.
- Nothing is ever overwritten or deleted. If the output exists, nothing is written.
- `pack-dir` skips files it cannot read or does not recognise (empty files, trades channels), saying which. A `.zst` that ends in
  the middle of a frame, as happens when a recorder is stopped mid-write, is packed from the part that can be read, with a
  warning; `pack` on its own refuses such a file.

Keep your raw files until you trust the packed ones.

## Venues

A venue is one exchange's recording format. Three are built in, and the venue is recognised from a recording's first lines:

| Venue | Channel | Book model |
|---|---|---|
| `coinbase` | `level2` | price levels |
| `bybit` | `orderbook.N` | price levels |
| `kraken` | `level3` | individual orders |

What each packed file keeps, and how big it is, is measured in the [usage notes](../USAGE.md#raw-recordings).

### Hours that follow each other

A per-order feed such as Kraken level3 sends a checksum of the book with every message. Carnet recomputes it from the book
instead of storing it, which needs the whole book. When a recording starts in the middle of the day, give it the packed file of
the hour before:

```bash
carnet pack 05.jsonl.zst --after 04.carnet
```

The final book of the earlier hour is written at the head of the new file, so the new file still unpacks on its own. `pack-dir`
does this by itself for hours of the same symbol that follow each other within a minute.

## In Python

```python
import carnet

text = open("10.jsonl", "rb").read()
data = carnet.pack(text)               # the venue is recognised from the first lines
assert carnet.unpack(data) == text     # pack checks this itself too

d = carnet.load(data)                  # numbers for analysis, without making text
prices = d["price"] * d["price_scale"]  # in the feed's own units, for example dollars
```

For a price-level venue, `load` gives per message `recv_ns`, `exch_ns`, `n_bids` and `n_asks`, and per row `side`, `price` and
`size`, with the rows of each message bids best first and then asks best first (`load(data, feed_order=True)` gives the feed's
own order where the file keeps it). The venue's own per-message numbers are in `d["columns"]` (Bybit's `seq`, say) and lines
such as heartbeats in `d["records"]`. For a per-order venue it gives per message `recv_ns`, `ts_ns`, `is_snapshot` and
`first_event`, and per event `msg`, `is_bid`, `kind` (0 add, 1 delete, 2 modify, 3 snapshot entry), `order`, `price`, `qty` and
`ev_ts_ns`, with the order ids in `d["ids"]`. [`carnet.load`](../reference/recordings.md#carnet.load) has the full list.

## Adding a venue

Every venue is a small class. A price-level feed subclasses [`carnet.LevelFeed`](../reference/venues.md#carnet.LevelFeed) and
a per-order feed subclasses [`carnet.OrderFeed`](../reference/venues.md#carnet.OrderFeed). The class says how one line of the
recording becomes a message and back again, and nothing else: storage, the round-trip check, the starting book, loading as arrays
and the command line are shared.

Here is a complete venue for a made-up feed whose lines look like `TOY,1000,990,B:100:1;S:101:7`:

```python
import re
import carnet

@carnet.register
class Toy(carnet.LevelFeed):
    name = "toy-csv"

    @classmethod
    def sniff(cls, head):                 # does a recording (its first bytes) look like this venue?
        return head[:4] == b"TOY,"

    @classmethod
    def configure(cls, lines):            # what writing the lines back needs
        return dict(symbol="TOY", price_decimals=0, size_decimals=0)

    def parse(self, line):                # one line -> a LevelMessage, or None to keep the line as text
        m = re.match(rb"TOY,(\d+),(\d+),(.*)\n\Z", line)
        if not m:
            return None
        rows = [(r[:1] == b"B", int(r.split(b":")[1]), int(r.split(b":")[2])) for r in m.group(3).split(b";")]
        return carnet.LevelMessage(int(m.group(1)), int(m.group(2)), rows)

    def render(self, msg):                # the line again, byte for byte
        rows = b";".join(b"%s:%d:%d" % (b"B" if b else b"S", p, q) for b, p, q in msg.rows)
        return b"TOY,%d,%d,%s\n" % (msg.recv_ns, msg.exch_ns, rows)
```

Prices and sizes are whole numbers in units of the feed's last decimal. `parse` may be loose: while packing, every line is
parsed and rendered again, and a line whose rendering differs from the original is kept as plain text. A mistake in an adapter
therefore costs space, never data.

Optional parts let a venue store more as numbers instead of text: `msg_fields` (extra whole numbers per message, such as
sequence numbers), `records` (other structured lines, such as heartbeats) and `refs` (let prices name earlier rows, which helps
where orders come and go at the same prices). A per-order feed also gives `id_size`, `id_to_bytes` and `id_from_bytes`, and may
give `depth`, `order_token` and `checksum` so the feed's own check values are recomputed from the book instead of stored. The
built-in venues in `carnet/venues/` are 45 to 75 lines each and make good templates.
