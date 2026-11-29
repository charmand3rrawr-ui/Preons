// Nomos "Themis-1568" proof-of-work, OpenCL kernel.
//
// PoW = BLAKE3_derive("compress", BLAKE3_XOF_derive("wide", header80)[0..196])
// See src/crypto/nomos_pow.cpp and themis1568.py for the reference.
//
// The host precomputes the chaining value after the first 64 header bytes
// (the "midstate"), so each nonce costs 8 BLAKE3 compressions:
// 4 to produce the 1,568-bit wide output and 4 to compress it to 256 bits.

#define CHUNK_START 1u
#define CHUNK_END   2u
#define ROOT        8u
#define DKM         64u   // DERIVE_KEY_MATERIAL

__constant uint IV[8] = {
    0x6A09E667u, 0xBB67AE85u, 0x3C6EF372u, 0xA54FF53Au,
    0x510E527Fu, 0x9B05688Cu, 0x1F83D9ABu, 0x5BE0CD19u
};

#define ROTR(x, n) rotate((uint)(x), (uint)(32 - (n)))

#define G(a, b, c, d, x, y) do {          \
    a = a + b + (x); d = ROTR(d ^ a, 16); \
    c = c + d;       b = ROTR(b ^ c, 12); \
    a = a + b + (y); d = ROTR(d ^ a, 8);  \
    c = c + d;       b = ROTR(b ^ c, 7);  \
} while (0)

#define ROUND(m) do {                                   \
    G(s0, s4, s8,  s12, m[0],  m[1]);                   \
    G(s1, s5, s9,  s13, m[2],  m[3]);                   \
    G(s2, s6, s10, s14, m[4],  m[5]);                   \
    G(s3, s7, s11, s15, m[6],  m[7]);                   \
    G(s0, s5, s10, s15, m[8],  m[9]);                   \
    G(s1, s6, s11, s12, m[10], m[11]);                  \
    G(s2, s7, s8,  s13, m[12], m[13]);                  \
    G(s3, s4, s9,  s14, m[14], m[15]);                  \
} while (0)

// out: 16 words if full != 0, else 8 words (chaining value only).
inline void compress(const uint cv[8], const uint m_in[16], uint counter,
                     uint blen, uint flags, uint out[16], int full)
{
    uint m[16], t[16];
    for (int i = 0; i < 16; i++) m[i] = m_in[i];
    uint s0 = cv[0], s1 = cv[1], s2 = cv[2], s3 = cv[3];
    uint s4 = cv[4], s5 = cv[5], s6 = cv[6], s7 = cv[7];
    uint s8 = IV[0], s9 = IV[1], s10 = IV[2], s11 = IV[3];
    uint s12 = counter, s13 = 0u, s14 = blen, s15 = flags;

    for (int r = 0; r < 7; r++) {
        ROUND(m);
        if (r < 6) {
            t[0] = m[2];  t[1] = m[6];  t[2] = m[3];  t[3] = m[10];
            t[4] = m[7];  t[5] = m[0];  t[6] = m[4];  t[7] = m[13];
            t[8] = m[1];  t[9] = m[11]; t[10] = m[12]; t[11] = m[5];
            t[12] = m[9]; t[13] = m[14]; t[14] = m[15]; t[15] = m[8];
            for (int i = 0; i < 16; i++) m[i] = t[i];
        }
    }
    out[0] = s0 ^ s8;  out[1] = s1 ^ s9;  out[2] = s2 ^ s10; out[3] = s3 ^ s11;
    out[4] = s4 ^ s12; out[5] = s5 ^ s13; out[6] = s6 ^ s14; out[7] = s7 ^ s15;
    if (full) {
        out[8]  = s8  ^ cv[0]; out[9]  = s9  ^ cv[1];
        out[10] = s10 ^ cv[2]; out[11] = s11 ^ cv[3];
        out[12] = s12 ^ cv[4]; out[13] = s13 ^ cv[5];
        out[14] = s14 ^ cv[6]; out[15] = s15 ^ cv[7];
    }
}

// job layout (uint words):
//   [0..7]   midstate: wide-stage CV after header bytes 0..63
//   [8..23]  header bytes 64..79 as 4 words, zero padded to 16 (word 11 = nonce)
//   [24..31] compress-stage key
//   [32..39] target, little-endian limbs (word 39 most significant)
inline void themis_pow(__constant const uint* job, uint nonce, uint pow[8])
{
    uint cv[8], m[16], o[16], w[64];
    for (int i = 0; i < 8; i++) cv[i] = job[i];
    for (int i = 0; i < 16; i++) m[i] = job[8 + i];
    m[3] = nonce;

    // Stage 1: 1,568-bit (196-byte, 49-word) extended output.
    for (uint t = 0; t < 4; t++) {
        compress(cv, m, t, 16u, CHUNK_END | ROOT | DKM, o, 1);
        for (int i = 0; i < 16; i++) w[t * 16 + i] = o[i];
    }

    // Stage 2: hash all 196 bytes down to 256 bits.
    uint k[8];
    for (int i = 0; i < 8; i++) k[i] = job[24 + i];
    uint b[16];
    for (int i = 0; i < 16; i++) b[i] = w[i];
    compress(k, b, 0u, 64u, CHUNK_START | DKM, o, 0);
    for (int i = 0; i < 8; i++) k[i] = o[i];
    for (int i = 0; i < 16; i++) b[i] = w[16 + i];
    compress(k, b, 0u, 64u, DKM, o, 0);
    for (int i = 0; i < 8; i++) k[i] = o[i];
    for (int i = 0; i < 16; i++) b[i] = w[32 + i];
    compress(k, b, 0u, 64u, DKM, o, 0);
    for (int i = 0; i < 8; i++) k[i] = o[i];
    b[0] = w[48];
    for (int i = 1; i < 16; i++) b[i] = 0u;
    compress(k, b, 0u, 4u, CHUNK_END | ROOT | DKM, o, 0);
    for (int i = 0; i < 8; i++) pow[i] = o[i];
}

__kernel void search(__constant const uint* job, uint nonce_base, __global uint* result)
{
    uint nonce = nonce_base + (uint)get_global_id(0);
    uint pow[8];
    themis_pow(job, nonce, pow);

    // pow <= target, comparing from the most significant limb down.
    for (int i = 7; i >= 0; i--) {
        uint t = job[32 + i];
        if (pow[i] < t) break;
        if (pow[i] > t) return;
    }
    if (atomic_inc(&result[0]) == 0) result[1] = nonce;
}

// Writes the full PoW hash for each nonce; used by --self-test.
__kernel void hash_only(__constant const uint* job, uint nonce_base, __global uint* out)
{
    uint gid = (uint)get_global_id(0);
    uint pow[8];
    themis_pow(job, nonce_base + gid, pow);
    for (int i = 0; i < 8; i++) out[gid * 8 + i] = pow[i];
}
