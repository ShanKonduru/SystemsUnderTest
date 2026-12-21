// Unit tests for services/common/batch_stats.cpp: nearest-rank percentile and the summary line.
#include <gtest/gtest.h>

#include "batch_stats.h"
#include <vector>
#include <string>
#include <stdexcept>
#include "test_support.h"

using namespace hc;

// Helpers kept for the tests below; one a removed test used may be unused.
#pragma warning(disable : 4505)
namespace {

namespace {
// Adds an adjudicated claim with billed and paid cents.
void AddAdj(hc::BatchStats& stats, std::int64_t billed, std::int64_t paid) {
    stats.Add("ADJUDICATED", billed, paid);
}
// Adds a rejected claim with billed cents and a reject code.
void AddRej(hc::BatchStats& stats, std::int64_t billed, std::string_view code) {
    stats.Add("REJECTED", billed, 0, code);
}
}

}  // namespace

// PaidPercentile returns the correct nearest-rank value for a nonzero percentile.
TEST(BatchStatsAgent, PaidPercentileNearestRank) {
    hc::BatchStats stats;
    AddAdj(stats, 100, 10);
    AddAdj(stats, 100, 20);
    AddAdj(stats, 100, 30);
    AddAdj(stats, 100, 40);
    AddAdj(stats, 100, 50);
    // sorted paid: 10,20,30,40,50
    // p=60: rank = ceil(60/100*5) = ceil(3.0) = 3, so sorted[2]=30
    EXPECT_EQ(stats.PaidPercentile(60.0), 30);
}

// Summary returns the correct formatted string including acceptance rate and claim counts.
TEST(BatchStatsAgent, SummaryFormatsAcceptanceRate) {
    hc::BatchStats stats;
    AddAdj(stats, 100, 90);
    AddRej(stats, 200, "V001");
    // AcceptanceRate = 0.5, so rate = "50.0"
    std::string summary = stats.Summary();
    EXPECT_NE(summary.find("2 claims, 1 adjudicated (50.0%"), std::string::npos);
}
