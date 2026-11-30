// Copyright (c) 2026 The Nomos developers
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#ifndef BITCOIN_CRYPTO_MLDSA_H
#define BITCOIN_CRYPTO_MLDSA_H

#include <stddef.h>

/**
 * ML-DSA-65 (NIST FIPS 204, security category 3), the post-quantum signature
 * scheme used by Nomos witness version 2 outputs. The implementation is the
 * public-domain PQClean "clean" code vendored in src/crypto/mldsa65.
 */
namespace mldsa65 {

static constexpr size_t SEED_SIZE = 32;     //!< FIPS 204 KeyGen_internal seed (xi)
static constexpr size_t RND_SIZE = 32;      //!< per-signature randomness (all zero = deterministic)
static constexpr size_t PUBKEY_SIZE = 1952;
static constexpr size_t SECKEY_SIZE = 4032;
static constexpr size_t SIG_SIZE = 3309;
static constexpr size_t MAX_CONTEXT_SIZE = 255;

/** Derive a key pair from a 32-byte seed. Deterministic. */
void KeyFromSeed(const unsigned char* seed, unsigned char* pubkey, unsigned char* seckey);

/** Sign msg under the FIPS 204 context string ctx. Returns false on bad input. */
bool Sign(const unsigned char* seckey, const unsigned char* msg, size_t msglen,
          const unsigned char* ctx, size_t ctxlen, const unsigned char* rnd, unsigned char* sig);

/** Verify a SIG_SIZE-byte signature. Returns false for any other length. */
bool Verify(const unsigned char* pubkey, const unsigned char* sig, size_t siglen,
            const unsigned char* msg, size_t msglen, const unsigned char* ctx, size_t ctxlen);

} // namespace mldsa65

#endif // BITCOIN_CRYPTO_MLDSA_H
