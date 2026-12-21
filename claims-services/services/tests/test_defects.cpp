// Planted defects: parsing, config and the behaviour each one changes (DESIGN.md section 11).
#include <gtest/gtest.h>

#include <cstdlib>

#include "config.h"
#include "defects.h"
#include "formula.h"

using namespace hc;

TEST(Defects, NoneByDefault) {
    EXPECT_TRUE(Defects{}.empty());
    EXPECT_TRUE(Defects::Parse("").empty());
    EXPECT_TRUE(Defects::Parse(" , ").empty());
    EXPECT_TRUE(Config{}.defects.empty());
}

TEST(Defects, ParsesACommaSeparatedListCaseInsensitively) {
    const auto d = Defects::Parse(" Units_Ignored ,coverage_end_exclusive,");
    EXPECT_TRUE(d.Has("units_ignored"));
    EXPECT_TRUE(d.Has("coverage_end_exclusive"));
    EXPECT_FALSE(d.Has("deductible_not_applied"));
    EXPECT_EQ(d.ToString(), "coverage_end_exclusive,units_ignored");  // KnownDefects() order
}

TEST(Defects, RefusesAnUnknownNameAndListsTheKnownOnes) {
    try {
        (void)Defects::Parse("units_ignored,nope");
        FAIL() << "expected std::invalid_argument";
    } catch (const std::invalid_argument& e) {
        const std::string what = e.what();
        EXPECT_NE(what.find("unknown defect 'nope'"), std::string::npos);
        EXPECT_NE(what.find("Known: coverage_end_exclusive, "), std::string::npos);
    }
}

TEST(Defects, EightKnownEachWithAService) {
    ASSERT_EQ(KnownDefects().size(), 8u);
    for (const auto& d : KnownDefects()) EXPECT_STRNE(d.service, "");
}

TEST(Defects, ConfigReadsTheDefectsSection) {
    const auto c = Config::Parse("[defects]\nenabled = deductible_not_applied\n");
    EXPECT_EQ(c.defects.ToString(), "deductible_not_applied");
    EXPECT_TRUE(Config::Parse("[defects]\nenabled =\n").defects.empty());
    EXPECT_THROW(Config::Parse("[defects]\nenabled = bogus\n"), ConfigError);
}

TEST(Defects, SetDefectsNamesTheSourceOnError) {
    Config c;
    try {
        c.SetDefects("bogus", kDefectsEnvVar);
        FAIL() << "expected ConfigError";
    } catch (const ConfigError& e) {
        EXPECT_EQ(std::string(e.what()).rfind("CLAIMSVC_DEFECTS: unknown defect", 0), 0u);
    }
}

namespace {

adjudicator::Breakdown Calc(const char* defect, adjudicator::FormulaInput in) {
    in.defects = Defects::Parse(defect);
    return adjudicator::Calculate(in);
}

adjudicator::FormulaInput Example() {  // DESIGN.md section 10: $150 billed, $120 fee, PA-PPO, $50 deductible
    adjudicator::FormulaInput in;
    in.billed_amount_cents = 15000;
    in.fee_cents = 12000;
    in.copay_cents = 2500;
    in.coinsurance_bps = 2000;
    in.deductible_remaining_cents = 5000;
    return in;
}

}  // namespace

TEST(Defects, UnitsIgnoredPricesOneUnit) {
    auto in = Example();
    in.units = 3;
    in.billed_amount_cents = 50000;
    EXPECT_EQ(Calc("", in).allowed, 36000);
    EXPECT_EQ(Calc("units_ignored", in).allowed, 12000);
}

TEST(Defects, CoinsuranceTruncatesRoundsDown) {
    auto in = Example();
    in.billed_amount_cents = 7513;  // remaining 13 after copay and deductible: 20% = 2.6 cents
    EXPECT_EQ(Calc("", in).coinsurance, 3);
    const auto b = Calc("coinsurance_truncates", in);
    EXPECT_EQ(b.coinsurance, 2);
    EXPECT_TRUE(b.Balanced());
}

TEST(Defects, SelfPayerUsesDeductible) {
    adjudicator::FormulaInput in;
    in.self_pay = true;
    in.billed_amount_cents = 3000;
    in.deductible_remaining_cents = 5000;
    EXPECT_EQ(Calc("", in).deductible, 0);
    const auto b = Calc("self_payer_uses_deductible", in);
    EXPECT_EQ(b.deductible, 3000);
    EXPECT_EQ(b.patient_resp, 3000);
    EXPECT_TRUE(b.Balanced());
}
