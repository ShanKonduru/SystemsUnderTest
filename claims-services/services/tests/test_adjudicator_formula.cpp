// Unit tests for the section 6.3 payment formula: table-driven cases, rounding, SELF pay,
// input checks, and a sweep that checks the invariants over many combinations.
#include <gtest/gtest.h>

#include <ostream>

#include "formula.h"

using namespace hc::adjudicator;

namespace {

struct Case {
    const char* name;
    FormulaInput in;
    Breakdown expected;  // allowed, copay, deductible, coinsurance, paid, patient_resp
};

void PrintTo(const Case& c, std::ostream* os) { *os << c.name; }

FormulaInput In(std::int64_t billed, int units, std::int64_t fee, std::int64_t copay, int bps,
                std::int64_t deductible, bool self_pay = false) {
    FormulaInput in;
    in.billed_amount_cents = billed;
    in.units = units;
    in.fee_cents = fee;
    in.copay_cents = copay;
    in.coinsurance_bps = bps;
    in.deductible_remaining_cents = deductible;
    in.self_pay = self_pay;
    return in;
}

Breakdown B(std::int64_t allowed, std::int64_t copay, std::int64_t deductible, std::int64_t coinsurance,
            std::int64_t paid, std::int64_t patient_resp) {
    return {allowed, copay, deductible, coinsurance, paid, patient_resp};
}

const Case kCases[] = {
    // Section 10.1: billed $150, allowed $120, copay $25, deductible $50, 20% coinsurance.
    {"worked_example_10_1", In(15000, 1, 12000, 2500, 2000, 5000), B(12000, 2500, 5000, 900, 3600, 8400)},
    {"deductible_already_met", In(15000, 1, 12000, 2500, 2000, 0), B(12000, 2500, 0, 1900, 7600, 4400)},
    {"deductible_partly_left", In(15000, 1, 12000, 2500, 2000, 1000), B(12000, 2500, 1000, 1700, 6800, 5200)},
    {"deductible_swallows_the_rest", In(15000, 1, 12000, 2500, 2000, 100000), B(12000, 2500, 9500, 0, 0, 12000)},
    {"billed_below_the_fee", In(10000, 1, 12000, 2500, 2000, 0), B(10000, 2500, 0, 1500, 6000, 4000)},
    {"fee_times_units", In(50000, 3, 12000, 2500, 2000, 0), B(36000, 2500, 0, 6700, 26800, 9200)},
    {"copay_larger_than_allowed", In(1500, 1, 1200, 2500, 2000, 5000), B(1200, 1200, 0, 0, 0, 1200)},
    {"govt_b_no_copay", In(9200, 1, 9200, 0, 2000, 25700), B(9200, 0, 9200, 0, 0, 9200)},
    {"zero_coinsurance", In(12000, 1, 12000, 0, 0, 0), B(12000, 0, 0, 0, 12000, 0)},
    {"full_coinsurance", In(12000, 1, 12000, 0, 10000, 0), B(12000, 0, 0, 12000, 0, 12000)},
    // Rounding half-up to the cent: coinsurance = (remaining * bps + 5000) / 10000.
    {"round_half_up_0_5", In(101, 1, 101, 100, 5000, 0), B(101, 100, 0, 1, 0, 101)},      // 0.5 -> 1
    {"round_half_up_1_5", In(103, 1, 103, 100, 5000, 0), B(103, 100, 0, 2, 1, 102)},      // 1.5 -> 2
    {"round_down_0_4999", In(101, 1, 101, 100, 4999, 0), B(101, 100, 0, 0, 1, 100)},      // 0.4999 -> 0
    {"round_payer_b_30pct", In(11500, 1, 11500, 2000, 3000, 333), B(11500, 2000, 333, 2750, 6417, 5083)},
    // SELF: allowed = billed, the patient owes everything, the deductible is not used.
    {"self_pay", In(15000, 1, 0, 0, 10000, 50000, true), B(15000, 0, 0, 15000, 0, 15000)},
    {"self_pay_units_ignored", In(15000, 4, 0, 2500, 2000, 0, true), B(15000, 0, 0, 15000, 0, 15000)},
};

class FormulaTable : public ::testing::TestWithParam<Case> {};

}  // namespace

TEST_P(FormulaTable, MatchesTheSpec) {
    const auto& c = GetParam();
    const auto b = Calculate(c.in);
    EXPECT_EQ(b.allowed, c.expected.allowed);
    EXPECT_EQ(b.copay, c.expected.copay);
    EXPECT_EQ(b.deductible, c.expected.deductible);
    EXPECT_EQ(b.coinsurance, c.expected.coinsurance);
    EXPECT_EQ(b.paid, c.expected.paid);
    EXPECT_EQ(b.patient_resp, c.expected.patient_resp);
    EXPECT_TRUE(b.Balanced());
}

INSTANTIATE_TEST_SUITE_P(Section6_3, FormulaTable, ::testing::ValuesIn(kCases),
                         [](const auto& info) { return std::string(info.param.name); });

TEST(Formula, InvariantsHoldEverywhere) {
    // allowed == paid + patient_resp, nothing negative, allowed <= billed, the deductible
    // never exceeds what was left, over a grid of realistic and edge values.
    int checked = 0;
    for (const std::int64_t billed : {1LL, 99LL, 15000LL, 100000000LL}) {
        for (const int units : {1, 2, 7}) {
            for (const std::int64_t fee : {0LL, 1LL, 300LL, 12000LL, 24000LL}) {
                for (const std::int64_t copay : {0LL, 1LL, 2500LL, 50000LL}) {
                    for (const int bps : {0, 1, 1500, 2000, 3333, 9999, 10000}) {
                        for (const std::int64_t ded : {0LL, 1LL, 5000LL, 25700LL, 100000LL}) {
                            for (const bool self : {false, true}) {
                                const auto in = In(billed, units, fee, copay, bps, ded, self);
                                const auto b = Calculate(in);
                                ASSERT_TRUE(b.Balanced()) << Describe(b);
                                ASSERT_GE(b.copay, 0);
                                ASSERT_GE(b.deductible, 0);
                                ASSERT_GE(b.coinsurance, 0);
                                ASSERT_GE(b.paid, 0);
                                ASSERT_LE(b.allowed, billed);
                                ASSERT_LE(b.deductible, ded);
                                if (self) ASSERT_EQ(b.paid, 0);
                                ++checked;
                            }
                        }
                    }
                }
            }
        }
    }
    EXPECT_EQ(checked, 4 * 3 * 5 * 4 * 7 * 5 * 2);
}

TEST(Formula, RejectsInputsAValidatedClaimCannotHave) {
    EXPECT_THROW(Calculate(In(15000, 0, 12000, 0, 0, 0)), std::invalid_argument);
    EXPECT_THROW(Calculate(In(0, 1, 12000, 0, 0, 0)), std::invalid_argument);
    EXPECT_THROW(Calculate(In(15000, 1, -1, 0, 0, 0)), std::invalid_argument);
    EXPECT_THROW(Calculate(In(15000, 1, 12000, -1, 0, 0)), std::invalid_argument);
    EXPECT_THROW(Calculate(In(15000, 1, 12000, 0, -1, 0)), std::invalid_argument);
    EXPECT_THROW(Calculate(In(15000, 1, 12000, 0, 10001, 0)), std::invalid_argument);
    EXPECT_THROW(Calculate(In(15000, 1, 12000, 0, 0, -1)), std::invalid_argument);
}

TEST(Formula, Describe) {
    EXPECT_EQ(Describe(Calculate(In(15000, 1, 12000, 2500, 2000, 5000))),
              "allowed 12000, paid 3600, patient 8400 (copay 2500, deductible 5000, coinsurance 900)");
}
