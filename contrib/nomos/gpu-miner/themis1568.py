"""Pure-Python reference of the Nomos "Themis-1568" proof-of-work.

This is the same algorithm as src/crypto/nomos_pow.cpp, written out from
the BLAKE3 compression function so the GPU miner can:
  * derive the two context keys,
  * precompute the per-job "midstate" (the first 64 header bytes never
    change while the nonce changes), and
  * double-check every solution the GPU finds before submitting it.

It is slow (pure Python) and only meant for those jobs and for tests.
"""

import struct

IV = [0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A,
      0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19]
PERM = [2, 6, 3, 10, 7, 0, 4, 13, 1, 11, 12, 5, 9, 14, 15, 8]

CHUNK_START = 1
CHUNK_END = 2
ROOT = 8
DERIVE_KEY_CONTEXT = 32
DERIVE_KEY_MATERIAL = 64

WIDE_CONTEXT = "Nomos 2026-11-29 proof-of-work wide v1 (Themis)"
COMPRESS_CONTEXT = "Nomos 2026-11-29 proof-of-work compress v1 (Themis)"
WIDE_BYTES = 196  # 1,568 bits

M32 = 0xFFFFFFFF


def _rotr(x, n):
    return ((x >> n) | (x << (32 - n))) & M32


def _g(s, a, b, c, d, x, y):
    s[a] = (s[a] + s[b] + x) & M32
    s[d] = _rotr(s[d] ^ s[a], 16)
    s[c] = (s[c] + s[d]) & M32
    s[b] = _rotr(s[b] ^ s[c], 12)
    s[a] = (s[a] + s[b] + y) & M32
    s[d] = _rotr(s[d] ^ s[a], 8)
    s[c] = (s[c] + s[d]) & M32
    s[b] = _rotr(s[b] ^ s[c], 7)


def compress(cv, m, counter, blen, flags):
    """BLAKE3 compression. cv: 8 words, m: 16 words. Returns 16 words."""
    s = list(cv) + IV[:4] + [counter & M32, (counter >> 32) & M32, blen, flags]
    m = list(m)
    for r in range(7):
        _g(s, 0, 4, 8, 12, m[0], m[1])
        _g(s, 1, 5, 9, 13, m[2], m[3])
        _g(s, 2, 6, 10, 14, m[4], m[5])
        _g(s, 3, 7, 11, 15, m[6], m[7])
        _g(s, 0, 5, 10, 15, m[8], m[9])
        _g(s, 1, 6, 11, 12, m[10], m[11])
        _g(s, 2, 7, 8, 13, m[12], m[13])
        _g(s, 3, 4, 9, 14, m[14], m[15])
        if r < 6:
            m = [m[i] for i in PERM]
    return [s[i] ^ s[i + 8] for i in range(8)] + [s[i + 8] ^ cv[i] for i in range(8)]


def words(block):
    block = block + b"\x00" * (64 - len(block))
    return list(struct.unpack("<16I", block))


def _blocks(data):
    if not data:
        return [b""]
    return [data[i:i + 64] for i in range(0, len(data), 64)]


def chunk_cv(key, data, base_flags):
    """Process all but the last block of a single chunk (<= 1024 bytes).
    Returns (cv, last_block_bytes, last_flags)."""
    assert len(data) <= 1024
    blocks = _blocks(data)
    cv = list(key)
    for i, blk in enumerate(blocks[:-1]):
        flags = base_flags | (CHUNK_START if i == 0 else 0)
        cv = compress(cv, words(blk), 0, 64, flags)[:8]
    last_flags = base_flags | CHUNK_END | ROOT | (CHUNK_START if len(blocks) == 1 else 0)
    return cv, blocks[-1], last_flags


def root_output(cv, last_block, last_flags, out_len):
    out = b""
    t = 0
    while len(out) < out_len:
        w = compress(cv, words(last_block), t, len(last_block), last_flags)
        out += struct.pack("<16I", *w)
        t += 1
    return out[:out_len]


def hash_with(key, data, base_flags, out_len):
    cv, last, flags = chunk_cv(key, data, base_flags)
    return root_output(cv, last, flags, out_len)


def derive_key_words(context):
    key = hash_with(IV, context.encode(), DERIVE_KEY_CONTEXT, 32)
    return list(struct.unpack("<8I", key))


WIDE_KEY = derive_key_words(WIDE_CONTEXT)
COMPRESS_KEY = derive_key_words(COMPRESS_CONTEXT)


def pow_hash(header80):
    """Return the 32-byte Themis-1568 PoW hash (little-endian, as in uint256)."""
    wide = hash_with(WIDE_KEY, header80, DERIVE_KEY_MATERIAL, WIDE_BYTES)
    return hash_with(COMPRESS_KEY, wide, DERIVE_KEY_MATERIAL, 32)


def header_midstate(header80):
    """CV after the first 64 header bytes (constant while the nonce changes)."""
    assert len(header80) == 80
    return compress(WIDE_KEY, words(header80[:64]), 0, 64, CHUNK_START | DERIVE_KEY_MATERIAL)[:8]


if __name__ == "__main__":
    # Self-check against the official BLAKE3 package if it is installed.
    import os
    try:
        import blake3
    except ImportError:
        raise SystemExit("install the 'blake3' package to run this self-check")
    for _ in range(20):
        h = os.urandom(80)
        w = blake3.blake3(h, derive_key_context=WIDE_CONTEXT).digest(length=WIDE_BYTES)
        ref = blake3.blake3(w, derive_key_context=COMPRESS_CONTEXT).digest(length=32)
        assert pow_hash(h) == ref
    print("themis1568.py matches the official BLAKE3 implementation")
