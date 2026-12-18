# Security

A file format reads data that may come from anywhere, so a file that crashes the reader, reads out of bounds or hangs it is a security bug.

**Please report such files privately**, through GitHub's "Report a vulnerability" button on this repository's Security tab, and not in a public issue. Attach the file if you can, or say how to make it. We aim to answer within a week.

Every release is fuzzed with damaged files under AddressSanitizer (`tools/fuzz_files.py`, run in CI). Every section of a file carries an XXH64 checksum, so accidental damage is reported as an error. The checksums are not a defence against deliberate tampering: they are not signatures.
