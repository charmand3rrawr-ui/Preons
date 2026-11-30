// Copyright (c) 2026 The Nomos developers
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#include <crypto/mldsa.h>

// The PQClean sources are compiled here as one translation unit, the same way
// libmw builds BLAKE3, so the build system needs no C compiler rules.
extern "C" {
#include <crypto/mldsa65/fips202.c>
#include <crypto/mldsa65/ntt.c>
#include <crypto/mldsa65/packing.c>
#include <crypto/mldsa65/poly.c>
#include <crypto/mldsa65/polyvec.c>
#include <crypto/mldsa65/reduce.c>
#include <crypto/mldsa65/rounding.c>
#include <crypto/mldsa65/sign.c>
#include <crypto/mldsa65/symmetric-shake.c>
}

static_assert(mldsa65::PUBKEY_SIZE == PQCLEAN_MLDSA65_CLEAN_CRYPTO_PUBLICKEYBYTES, "pubkey size");
static_assert(mldsa65::SECKEY_SIZE == PQCLEAN_MLDSA65_CLEAN_CRYPTO_SECRETKEYBYTES, "seckey size");
static_assert(mldsa65::SIG_SIZE == PQCLEAN_MLDSA65_CLEAN_CRYPTO_BYTES, "signature size");
static_assert(mldsa65::SEED_SIZE == SEEDBYTES && mldsa65::RND_SIZE == RNDBYTES, "seed sizes");

namespace mldsa65 {

void KeyFromSeed(const unsigned char* seed, unsigned char* pubkey, unsigned char* seckey)
{
    PQCLEAN_MLDSA65_CLEAN_crypto_sign_keypair_from_seed(pubkey, seckey, seed);
}

bool Sign(const unsigned char* seckey, const unsigned char* msg, size_t msglen,
          const unsigned char* ctx, size_t ctxlen, const unsigned char* rnd, unsigned char* sig)
{
    if (ctxlen > MAX_CONTEXT_SIZE) return false;
    size_t siglen = 0;
    if (PQCLEAN_MLDSA65_CLEAN_crypto_sign_signature_ctx(sig, &siglen, msg, msglen, ctx, ctxlen, rnd, seckey) != 0) return false;
    return siglen == SIG_SIZE;
}

bool Verify(const unsigned char* pubkey, const unsigned char* sig, size_t siglen,
            const unsigned char* msg, size_t msglen, const unsigned char* ctx, size_t ctxlen)
{
    if (siglen != SIG_SIZE || ctxlen > MAX_CONTEXT_SIZE) return false;
    return PQCLEAN_MLDSA65_CLEAN_crypto_sign_verify_ctx(sig, siglen, msg, msglen, ctx, ctxlen, pubkey) == 0;
}

} // namespace mldsa65
