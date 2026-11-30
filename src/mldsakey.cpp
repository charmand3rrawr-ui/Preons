// Copyright (c) 2026 The Nomos developers
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#include <mldsakey.h>

#include <crypto/mldsa.h>
#include <hash.h>
#include <key.h>
#include <random.h>
#include <script/interpreter.h>
#include <support/cleanse.h>

CMLDSAKey CMLDSAKey::FromSecp256k1(const CKey& key)
{
    CMLDSAKey out;
    if (!key.IsValid()) return out;
    static const CHashWriter HASHER_MLDSA_SEED = TaggedHash("Nomos/ML-DSA-65/seed");
    CHashWriter hasher(HASHER_MLDSA_SEED);
    hasher.write(reinterpret_cast<const char*>(key.begin()), key.size());
    uint256 seed = hasher.GetSHA256();
    out.m_seckey.resize(mldsa65::SECKEY_SIZE);
    out.m_pubkey.resize(mldsa65::PUBKEY_SIZE);
    mldsa65::KeyFromSeed(seed.begin(), out.m_pubkey.data(), out.m_seckey.data());
    memory_cleanse(seed.begin(), seed.size());
    return out;
}

uint256 CMLDSAKey::GetProgram() const
{
    return MLDSAProgram(m_pubkey);
}

bool CMLDSAKey::SignTx(const uint256& sighash, std::vector<unsigned char>& sig) const
{
    if (!IsValid()) return false;
    unsigned char rnd[mldsa65::RND_SIZE];
    GetStrongRandBytes(rnd, sizeof(rnd));
    sig.resize(mldsa65::SIG_SIZE);
    const bool ok = mldsa65::Sign(m_seckey.data(), sighash.begin(), sighash.size(),
                                  reinterpret_cast<const unsigned char*>(MLDSA_TX_SIGNATURE_CONTEXT), sizeof(MLDSA_TX_SIGNATURE_CONTEXT) - 1,
                                  rnd, sig.data());
    memory_cleanse(rnd, sizeof(rnd));
    if (!ok) sig.clear();
    return ok;
}
