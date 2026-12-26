# Glossary

The words this project uses for what is inside a file. A docstring that uses one of them either says what it means or belongs to a page
that links here.

## The data

**Order book**
:   All orders that wait on an exchange for a buyer or a seller. [Limit order books in brief](getting-started/order-books.md) explains it
    from the start.

**Price level**
:   All waiting orders at one price on one side of the book. A price-level feed sends the total size at a price whenever it changes.

**Message**
:   One update as the exchange sent it. It can change several price levels at once.

**Row**
:   One price level changed by one message: a side, a price and the new size. A size of 0 removes the level.

**Receive time**
:   When a message reached the recorder, in nanoseconds since 1970. The column `ts_recv`.

**Exchange time**
:   The time the exchange wrote into a message. The column `ts_exch`.

## The file

**Layout**
:   The way a whole table is stored: `levels`, `snapshots`, `itch` or `columns`. See [table layouts](user-guide/layouts.md).

**Block**
:   A stretch of a price-level file that can be read without the rest. It has its own header, checksum and code tables.

**Header**
:   The first bytes of a block or a file. They say what follows and hold numbers that a reader needs first.

**Stream**
:   One kind of value from a whole block, stored together, for example all high parts of the gaps. Similar values next to each other
    compress better than mixed ones.

**Entropy**
:   The least room that a coder needs for a value, given how common it is. A value that makes up half of a stream needs one bit, one in a
    thousand needs ten.

## Times

**Gap**
:   How long after the message before it a message was received.

**Delay**
:   How long after its exchange time a message was received.

**Step**
:   How much later the exchange time of a message is than that of the message before it. Some blocks store steps instead of delays.

**Low bits and high part**
:   The two pieces into which a number is cut before it is stored. The low bits are its last binary digits. They are close to random, so
    they are stored as they are. The high part is the rest. It is small and repeats, so it compresses well. With 4 low bits, 1300 has the
    high part 81 and the low bits 4, because 1300 = 81 × 2⁴ + 4.

**Escape**
:   A marker that says: the value did not fit here, look for it in a separate list. The high part of a time gets one byte, and 255 is
    its escape.
