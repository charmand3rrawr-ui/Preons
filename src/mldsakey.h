// Copyright (c) 2026 The Nomos developers
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#ifndef BITCOIN_MLDSAKEY_H
#define BITCOIN_MLDSAKEY_H

#include <support/allocators/secure.h>
#include <uint256.h>

#include <vector>

class CKey;

/**
 * An ML-DSA-65 (FIPS 204) key pair used for Nomos quantum-safe (witness v2) outputs.
 *
 * Nomos derives the ML-DSA key deterministically from one of the wallet's
 * ordinary secp256k1 private keys:
 *
 *     seed = TaggedHash("Nomos/ML-DSA-65/seed", secp256k1 private key)
 *     (pk, sk) = ML-DSA-65.KeyGen_internal(seed)
 *
 * so every existing backup (dumpwallet, WIF, HD seed) also backs up the
 * quantum-safe coins, and no new key material has to be stored. The secp256k1
 * public key of such a key is never revealed on chain by a quantum-safe spend,
 * which is what keeps the derivation out of reach of a quantum computer: do
 * not also receive to the old-style addresses of the same key.
 */
class CMLDSAKey
{
public:
    using SecretBytes = std::vector<unsigned char, secure_allocator<unsigned char>>;

    /** Derive the quantum-safe key belonging to a valid secp256k1 key. */
    static CMLDSAKey FromSecp256k1(const CKey& key);

    bool IsValid() const { return !m_seckey.empty(); }
    const std::vector<unsigned char>& GetPubKey() const { return m_pubkey; }
    /** The 32-byte witness v2 program for this key (see MLDSAProgram). */
    uint256 GetProgram() const;

    /**
     * Sign a 32-byte transaction digest under the Nomos transaction context
     * string. Uses fresh randomness (FIPS 204 "hedged" signing).
     */
    bool SignTx(const uint256& sighash, std::vector<unsigned char>& sig) const;

private:
    SecretBytes m_seckey;
    std::vector<unsigned char> m_pubkey;
};

#endif // BITCOIN_MLDSAKEY_H
