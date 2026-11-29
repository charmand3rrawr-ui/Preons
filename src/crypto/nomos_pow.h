// Copyright (c) 2026 The Nomos developers
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#ifndef NOMOS_CRYPTO_NOMOS_POW_H
#define NOMOS_CRYPTO_NOMOS_POW_H

#include <stddef.h>
#include <stdint.h>

/**
 * Nomos proof-of-work hash ("Themis-1568").
 *
 * Step 1 (wide):     W = BLAKE3-XOF(derive_key = NOMOS_POW_WIDE_CONTEXT, header)
 *                    read out to NOMOS_POW_WIDE_BYTES = 196 bytes (1,568 bits).
 * Step 2 (compress): P = BLAKE3(derive_key = NOMOS_POW_COMPRESS_CONTEXT, W)
 *                    256-bit result, compared against the block target.
 *
 * Step 2 exists because the first 32 bytes of a BLAKE3 XOF stream are
 * identical to the ordinary 256-bit digest. Hashing the whole 1,568-bit
 * output again means every one of its bits influences the PoW value.
 */
static constexpr size_t NOMOS_POW_WIDE_BYTES = 196; // 1,568 bits
static constexpr size_t NOMOS_POW_OUTPUT_BYTES = 32;
extern const char* const NOMOS_POW_WIDE_CONTEXT;
extern const char* const NOMOS_POW_COMPRESS_CONTEXT;

/** Compute the 1,568-bit wide BLAKE3 digest of data. */
void NomosPowWide(const unsigned char* data, size_t len, unsigned char out[NOMOS_POW_WIDE_BYTES]);

/** Compute the full Nomos PoW hash (256-bit) of data. */
void NomosPowHash(const unsigned char* data, size_t len, unsigned char out[NOMOS_POW_OUTPUT_BYTES]);

#endif // NOMOS_CRYPTO_NOMOS_POW_H
