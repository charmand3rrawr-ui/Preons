// Copyright (c) 2026 The Nomos developers
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#include <chainparams.h>
#include <crypto/mldsa.h>
#include <crypto/sha256.h>
#include <key.h>
#include <key_io.h>
#include <mldsakey.h>
#include <policy/policy.h>
#include <script/interpreter.h>
#include <script/sign.h>
#include <script/signingprovider.h>
#include <script/standard.h>
#include <test/data/mldsa65_acvp.json.h>
#include <test/util/setup_common.h>
#include <test/util/transaction_utils.h>
#include <util/strencodings.h>

#include <boost/test/unit_test.hpp>

#include <univalue.h>

extern UniValue read_json(const std::string& jsondata);

namespace {

std::string Sha256Hex(const std::vector<unsigned char>& data)
{
    unsigned char out[CSHA256::OUTPUT_SIZE];
    CSHA256().Write(data.data(), data.size()).Finalize(out);
    return HexStr(out);
}

const std::vector<unsigned char> CTX(MLDSA_TX_SIGNATURE_CONTEXT, MLDSA_TX_SIGNATURE_CONTEXT + sizeof(MLDSA_TX_SIGNATURE_CONTEXT) - 1);

struct QuantumSpend {
    CKey key;
    CMLDSAKey mldsa;
    CScript script_pubkey;
    FlatSigningProvider provider;
    CTransactionRef credit;
    CMutableTransaction spend;
    static constexpr int AMOUNT = 5000000;

    QuantumSpend()
    {
        key.MakeNewKey(true);
        mldsa = CMLDSAKey::FromSecp256k1(key);
        script_pubkey = GetScriptForDestination(MLDSADestination(mldsa.GetProgram()));
        provider.keys[key.GetPubKey().GetID()] = key;
        provider.mldsa_keys[mldsa.GetProgram()] = MLDSAKeyInfo{key.GetPubKey().GetID(), mldsa.GetPubKey()};
        credit = MakeTransactionRef(BuildCreditingTransaction(script_pubkey, AMOUNT));
        spend = BuildSpendingTransaction(CScript(), CScriptWitness(), *credit);
    }

    bool Sign(int hashtype = SIGHASH_ALL)
    {
        return SignSignature(provider, script_pubkey, spend, 0, AMOUNT, hashtype);
    }

    bool Verify(ScriptError& err, unsigned int flags = STANDARD_SCRIPT_VERIFY_FLAGS, CAmount amount = AMOUNT) const
    {
        const CScriptWitness& witness = spend.vin[0].scriptWitness;
        return VerifyScript(spend.vin[0].scriptSig, script_pubkey, &witness, flags, MutableTransactionSignatureChecker(&spend, 0, amount), &err);
    }
};

} // namespace

BOOST_FIXTURE_TEST_SUITE(mldsa_tests, BasicTestingSetup)

BOOST_AUTO_TEST_CASE(mldsa65_nist_vectors)
{
    UniValue tests = read_json(std::string(json_tests::mldsa65_acvp, json_tests::mldsa65_acvp + sizeof(json_tests::mldsa65_acvp)));
    // read_json wraps the document: it must be an object here.
    const UniValue& doc = tests.isArray() ? tests[0] : tests;

    const UniValue& keygen = find_value(doc, "keyGen");
    BOOST_REQUIRE(keygen.size() > 0);
    for (size_t i = 0; i < keygen.size(); ++i) {
        const UniValue& t = keygen[i];
        const auto seed = ParseHex(find_value(t, "seed").get_str());
        std::vector<unsigned char> pk(mldsa65::PUBKEY_SIZE), sk(mldsa65::SECKEY_SIZE);
        mldsa65::KeyFromSeed(seed.data(), pk.data(), sk.data());
        BOOST_CHECK_EQUAL(Sha256Hex(pk), find_value(t, "pk_sha256").get_str());
        BOOST_CHECK_EQUAL(Sha256Hex(sk), find_value(t, "sk_sha256").get_str());
    }

    const UniValue& siggen = find_value(doc, "sigGen");
    BOOST_REQUIRE(siggen.size() > 0);
    for (size_t i = 0; i < siggen.size(); ++i) {
        const UniValue& t = siggen[i];
        const auto sk = ParseHex(find_value(t, "sk").get_str());
        const auto msg = ParseHex(find_value(t, "message").get_str());
        const auto ctx = ParseHex(find_value(t, "context").get_str());
        const auto rnd = ParseHex(find_value(t, "rnd").get_str());
        std::vector<unsigned char> sig(mldsa65::SIG_SIZE);
        BOOST_REQUIRE(mldsa65::Sign(sk.data(), msg.data(), msg.size(), ctx.data(), ctx.size(), rnd.data(), sig.data()));
        BOOST_CHECK_EQUAL(Sha256Hex(sig), find_value(t, "sig_sha256").get_str());
    }

    const UniValue& sigver = find_value(doc, "sigVer");
    BOOST_REQUIRE(sigver.size() > 0);
    for (size_t i = 0; i < sigver.size(); ++i) {
        const UniValue& t = sigver[i];
        const auto pk = ParseHex(find_value(t, "pk").get_str());
        const auto msg = ParseHex(find_value(t, "message").get_str());
        const auto ctx = ParseHex(find_value(t, "context").get_str());
        const auto sig = ParseHex(find_value(t, "signature").get_str());
        BOOST_CHECK_EQUAL(mldsa65::Verify(pk.data(), sig.data(), sig.size(), msg.data(), msg.size(), ctx.data(), ctx.size()),
                          find_value(t, "valid").get_bool());
    }
}

BOOST_AUTO_TEST_CASE(mldsa_key_derivation)
{
    CKey a, b;
    a.MakeNewKey(true);
    b.MakeNewKey(true);
    const CMLDSAKey ka1 = CMLDSAKey::FromSecp256k1(a), ka2 = CMLDSAKey::FromSecp256k1(a), kb = CMLDSAKey::FromSecp256k1(b);
    BOOST_CHECK(ka1.IsValid());
    BOOST_CHECK_EQUAL(ka1.GetPubKey().size(), mldsa65::PUBKEY_SIZE);
    BOOST_CHECK(ka1.GetPubKey() == ka2.GetPubKey()); // deterministic
    BOOST_CHECK(ka1.GetPubKey() != kb.GetPubKey());
    BOOST_CHECK(ka1.GetProgram() == MLDSAProgram(ka1.GetPubKey()));
    BOOST_CHECK(!CMLDSAKey::FromSecp256k1(CKey()).IsValid());

    // Signatures are hedged (randomised) but always verify.
    const uint256 msg = uint256S("4e6f6d6f73");
    std::vector<unsigned char> s1, s2;
    BOOST_REQUIRE(ka1.SignTx(msg, s1));
    BOOST_REQUIRE(ka1.SignTx(msg, s2));
    BOOST_CHECK(s1 != s2);
    BOOST_CHECK(mldsa65::Verify(ka1.GetPubKey().data(), s1.data(), s1.size(), msg.begin(), 32, CTX.data(), CTX.size()));
    BOOST_CHECK(mldsa65::Verify(ka1.GetPubKey().data(), s2.data(), s2.size(), msg.begin(), 32, CTX.data(), CTX.size()));
    BOOST_CHECK(!mldsa65::Verify(kb.GetPubKey().data(), s1.data(), s1.size(), msg.begin(), 32, CTX.data(), CTX.size()));
    // The FIPS 204 context string separates Nomos transaction signatures from any other use of the key.
    BOOST_CHECK(!mldsa65::Verify(ka1.GetPubKey().data(), s1.data(), s1.size(), msg.begin(), 32, nullptr, 0));
}

BOOST_AUTO_TEST_CASE(mldsa_address_and_solver)
{
    QuantumSpend q;
    std::vector<std::vector<unsigned char>> solutions;
    BOOST_CHECK(Solver(q.script_pubkey, solutions) == TxoutType::WITNESS_V2_MLDSA);
    BOOST_CHECK_EQUAL(q.script_pubkey.size(), 34U);
    BOOST_CHECK_EQUAL(q.script_pubkey[0], OP_2);
    TxoutType type;
    BOOST_CHECK(IsStandard(q.script_pubkey, type));

    CTxDestination dest;
    BOOST_REQUIRE(ExtractDestination(q.script_pubkey, dest));
    uint256 program;
    BOOST_CHECK(IsMLDSADestination(dest, &program));
    BOOST_CHECK(program == q.mldsa.GetProgram());

    const std::string addr = EncodeDestination(dest);
    BOOST_CHECK_EQUAL(addr.substr(0, 5), "nms1z"); // witness version 2, bech32m
    BOOST_CHECK(DecodeDestination(addr) == dest);
    SelectParams(CBaseChainParams::REGTEST);
    BOOST_CHECK_EQUAL(EncodeDestination(dest).substr(0, 6), "rnms1z");
    SelectParams(CBaseChainParams::MAIN);
}

BOOST_AUTO_TEST_CASE(mldsa_spend)
{
    ScriptError err;
    {
        QuantumSpend q;
        BOOST_REQUIRE(q.Sign());
        const auto& stack = q.spend.vin[0].scriptWitness.stack;
        BOOST_REQUIRE_EQUAL(stack.size(), 2U);
        BOOST_CHECK_EQUAL(stack[0].size(), MLDSA_WITNESS_SIG_SIZE);
        BOOST_CHECK_EQUAL(stack[1].size(), mldsa65::PUBKEY_SIZE);
        BOOST_CHECK(q.Verify(err));
        BOOST_CHECK_EQUAL(err, SCRIPT_ERR_OK);
        // Same rules apply when only the consensus flags are used.
        BOOST_CHECK(q.Verify(err, SCRIPT_VERIFY_P2SH | SCRIPT_VERIFY_WITNESS | SCRIPT_VERIFY_MLDSA));
        // The signature commits to the amount being spent.
        BOOST_CHECK(!q.Verify(err, STANDARD_SCRIPT_VERIFY_FLAGS, QuantumSpend::AMOUNT + 1));
        BOOST_CHECK_EQUAL(err, SCRIPT_ERR_MLDSA_SIG);
        // Witness v2 cost counts as signature operations.
        BOOST_CHECK_EQUAL(CountWitnessSigOps(q.spend.vin[0].scriptSig, q.script_pubkey, &q.spend.vin[0].scriptWitness, STANDARD_SCRIPT_VERIFY_FLAGS), (size_t)MLDSA_SIGOP_COST);

        // Changing an output after signing breaks the signature.
        CMutableTransaction changed = q.spend;
        changed.vout[0].nValue -= 1;
        BOOST_CHECK(!VerifyScript(changed.vin[0].scriptSig, q.script_pubkey, &changed.vin[0].scriptWitness, STANDARD_SCRIPT_VERIFY_FLAGS, MutableTransactionSignatureChecker(&changed, 0, QuantumSpend::AMOUNT), &err));
        BOOST_CHECK_EQUAL(err, SCRIPT_ERR_MLDSA_SIG);
    }
    for (int hashtype : std::vector<int>{SIGHASH_NONE, SIGHASH_SINGLE, SIGHASH_ALL | SIGHASH_ANYONECANPAY}) {
        QuantumSpend q;
        BOOST_REQUIRE(q.Sign(hashtype));
        BOOST_CHECK(q.Verify(err));
        BOOST_CHECK_EQUAL(q.spend.vin[0].scriptWitness.stack[0].back(), hashtype);
    }
    {
        // Flipped signature bit.
        QuantumSpend q;
        BOOST_REQUIRE(q.Sign());
        q.spend.vin[0].scriptWitness.stack[0][1000] ^= 1;
        BOOST_CHECK(!q.Verify(err));
        BOOST_CHECK_EQUAL(err, SCRIPT_ERR_MLDSA_SIG);
    }
    {
        // Invalid sighash types.
        for (uint8_t hashtype : std::vector<uint8_t>{0x00, 0x04, 0x41, 0xff}) {
            QuantumSpend q;
            BOOST_REQUIRE(q.Sign());
            q.spend.vin[0].scriptWitness.stack[0].back() = hashtype;
            BOOST_CHECK(!q.Verify(err));
            BOOST_CHECK_EQUAL(err, SCRIPT_ERR_MLDSA_SIG_HASHTYPE);
        }
    }
    {
        // Another key's (valid) signature and public key do not match the program.
        QuantumSpend q, other;
        other.spend = q.spend;
        BOOST_REQUIRE(SignSignature(other.provider, other.script_pubkey, other.spend, 0, QuantumSpend::AMOUNT, SIGHASH_ALL));
        q.spend.vin[0].scriptWitness = other.spend.vin[0].scriptWitness;
        BOOST_CHECK(!q.Verify(err));
        BOOST_CHECK_EQUAL(err, SCRIPT_ERR_WITNESS_PROGRAM_MISMATCH);
    }
    {
        // Wrong witness shapes.
        QuantumSpend q;
        BOOST_REQUIRE(q.Sign());
        const CScriptWitness good = q.spend.vin[0].scriptWitness;
        auto check_size_error = [&](CScriptWitness w) {
            q.spend.vin[0].scriptWitness = std::move(w);
            BOOST_CHECK(!q.Verify(err));
            BOOST_CHECK_EQUAL(err, SCRIPT_ERR_MLDSA_WITNESS_SIZE);
        };
        CScriptWitness w = good; w.stack.pop_back(); check_size_error(w);
        w = good; w.stack.push_back({}); check_size_error(w);
        w = good; w.stack[0].pop_back(); check_size_error(w);
        w = good; w.stack[0].push_back(SIGHASH_ALL); check_size_error(w);
        w = good; w.stack[1].push_back(0); check_size_error(w);
        check_size_error(CScriptWitness());
        // Without the Nomos flag, witness v2 is an unknown (anyone-can-spend) program as before.
        q.spend.vin[0].scriptWitness = CScriptWitness();
        BOOST_CHECK(q.Verify(err, SCRIPT_VERIFY_P2SH | SCRIPT_VERIFY_WITNESS));
    }
    {
        // A signer without the private key cannot sign, and the dummy signer sizes the witness exactly.
        QuantumSpend q;
        FlatSigningProvider public_only = q.provider;
        public_only.keys.clear();
        BOOST_CHECK(!SignSignature(public_only, q.script_pubkey, q.spend, 0, QuantumSpend::AMOUNT, SIGHASH_ALL));
        SignatureData sigdata;
        BOOST_CHECK(ProduceSignature(public_only, DUMMY_SIGNATURE_CREATOR, q.script_pubkey, sigdata));
        BOOST_REQUIRE_EQUAL(sigdata.scriptWitness.stack.size(), 2U);
        BOOST_CHECK_EQUAL(sigdata.scriptWitness.stack[0].size(), MLDSA_WITNESS_SIG_SIZE);
        BOOST_CHECK_EQUAL(sigdata.scriptWitness.stack[1].size(), mldsa65::PUBKEY_SIZE);
    }
}

BOOST_AUTO_TEST_SUITE_END()
