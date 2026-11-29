// Copyright (c) 2026 The Nomos developers
// Distributed under the MIT software license, see the accompanying
// file COPYING or http://www.opensource.org/licenses/mit-license.php.

#ifndef NOMOS_CONSENSUS_NOMOS_H
#define NOMOS_CONSENSUS_NOMOS_H

#include <amount.h>

/**
 * Nomos economic rules (all consensus-critical).
 *
 *  - Every block pays a flat 6 NMS subsidy until NOMOS_MAX_SUPPLY is issued.
 *  - Every transaction must pay a fee of at least 0.0001% (1 part per
 *    million) of the total value of its outputs, rounded up.
 *  - 20% of every block's reward (subsidy + fees) must be paid to the
 *    chain's fixed admin script. The miner keeps the other 80%.
 */

//! Flat block subsidy: Themis's sacred number.
static constexpr CAmount NOMOS_BLOCK_SUBSIDY = 6 * COIN;

//! Required fee, in parts per million of the value sent (0.0001%).
static constexpr CAmount NOMOS_FEE_PPM = 1;

//! Share of every block reward that belongs to the admin script (1/5 = 20%).
static constexpr CAmount NOMOS_ADMIN_SHARE_DIVISOR = 5;
static constexpr int NOMOS_ADMIN_SHARE_PERCENT = 20;

/** Minimum fee a transaction sending value_out must pay. */
inline CAmount NomosRequiredFee(CAmount value_out)
{
    if (value_out <= 0) return 0;
    // ceil(value_out * PPM / 1,000,000) without overflow (value_out <= MAX_MONEY < 2^63).
    return value_out / 1000000 * NOMOS_FEE_PPM + ((value_out % 1000000) * NOMOS_FEE_PPM + 999999) / 1000000;
}

/** Amount of a block reward that must go to the admin script (rounded down). */
inline CAmount NomosAdminShare(CAmount block_reward)
{
    return block_reward / NOMOS_ADMIN_SHARE_DIVISOR;
}

#endif // NOMOS_CONSENSUS_NOMOS_H
