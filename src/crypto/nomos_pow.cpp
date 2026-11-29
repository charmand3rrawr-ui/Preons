// Copyright (c) 2026 The Nomos developers
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#include <crypto/nomos_pow.h>

#include <crypto/blake3/blake3.h>

const char* const NOMOS_POW_WIDE_CONTEXT = "Nomos 2026-11-29 proof-of-work wide v1 (Themis)";
const char* const NOMOS_POW_COMPRESS_CONTEXT = "Nomos 2026-11-29 proof-of-work compress v1 (Themis)";

void NomosPowWide(const unsigned char* data, size_t len, unsigned char out[NOMOS_POW_WIDE_BYTES])
{
    blake3_hasher hasher;
    blake3_hasher_init_derive_key(&hasher, NOMOS_POW_WIDE_CONTEXT);
    blake3_hasher_update(&hasher, data, len);
    blake3_hasher_finalize(&hasher, out, NOMOS_POW_WIDE_BYTES);
}

void NomosPowHash(const unsigned char* data, size_t len, unsigned char out[NOMOS_POW_OUTPUT_BYTES])
{
    unsigned char wide[NOMOS_POW_WIDE_BYTES];
    NomosPowWide(data, len, wide);

    blake3_hasher hasher;
    blake3_hasher_init_derive_key(&hasher, NOMOS_POW_COMPRESS_CONTEXT);
    blake3_hasher_update(&hasher, wide, sizeof(wide));
    blake3_hasher_finalize(&hasher, out, NOMOS_POW_OUTPUT_BYTES);
}
