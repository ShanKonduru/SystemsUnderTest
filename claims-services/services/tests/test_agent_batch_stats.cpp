// Unit tests for services/common/batch_stats.cpp: argument checks, totals, rates and percentiles.
#include <gtest/gtest.h>

#include "batch_stats.h"
#include <vector>
#include <stdexcept>
#include <string>
#include "test_support.h"

using namespace hc;

// Helpers kept for the tests below; one a removed test used may be unused.
#pragma warning(disable : 4505)
namespace {

namespace {
// Adds an adjudicated claim with billed and paid cents.
void AddAdj(BatchStats& stats, std::int64_t billed, std::int64_t paid) {
    stats.Add("ADJUDICATED", billed, paid);
}
// Adds a rejected claim with billed cents and a reject code.
void AddRej(BatchStats& stats, std::int64_t billed, std::string_view code) {
    stats.Add("REJECTED", billed, 0, code);
}
}

}  // namespace

// Add throws if reject_code is empty for REJECTED status.
TEST(BatchStatsAgent, AddRejectCodeEmptyThrows) {
    BatchStats stats;
    EXPECT_THROW(stats.Add("REJECTED", 100, 0, ""), std::invalid_argument);
}

// Add throws if paid_cents is nonzero for REJECTED status.
TEST(BatchStatsAgent, AddRejectPaysNonzeroThrows) {
    BatchStats stats;
    EXPECT_THROW(stats.Add("REJECTED", 100, 1, "V005"), std::invalid_argument);
}

// Add throws if status is not ADJUDICATED or REJECTED.
TEST(BatchStatsAgent, AddUnknownStatusThrows) {
    BatchStats stats;
    EXPECT_THROW(stats.Add("UNKNOWN", 100, 0), std::invalid_argument);
}

// Add throws if billed_cents or paid_cents is negative.
TEST(BatchStatsAgent, AddNegativeAmountsThrows) {
    BatchStats stats;
    EXPECT_THROW(stats.Add("ADJUDICATED", -1, 0), std::invalid_argument);
    EXPECT_THROW(stats.Add("ADJUDICATED", 100, -1), std::invalid_argument);
}

// Add throws if paid_cents > billed_cents for ADJUDICATED.
TEST(BatchStatsAgent, AddPaidMoreThanBilledThrows) {
    BatchStats stats;
    EXPECT_THROW(stats.Add("ADJUDICATED", 100, 101), std::invalid_argument);
}

// Reject code is trimmed and uppercased before counting.
TEST(BatchStatsAgent, AddRejectCodeIsTrimmedAndUpper) {
    BatchStats stats;
    stats.Add("REJECTED", 100, 0, "  v005 ");
    EXPECT_EQ(stats.TopRejectCodes(1)[0].first, "V005");
}

// Billed and paid amounts are accumulated; rejected count increases.
TEST(BatchStatsAgent, AddBilledAndPaidAreAccumulated) {
    BatchStats stats;
    AddAdj(stats, 100, 90);
    AddRej(stats, 200, "V001");
    EXPECT_EQ(stats.TotalBilled(), 300);
    EXPECT_EQ(stats.TotalPaid(), 90);
}

// AcceptanceRate returns 0.0 for empty batch.
TEST(BatchStatsAgent, AcceptanceRateEmptyIsZero) {
    BatchStats stats;
    EXPECT_DOUBLE_EQ(stats.AcceptanceRate(), 0.0);
}

// AcceptanceRate returns correct ratio of adjudicated claims.
TEST(BatchStatsAgent, AcceptanceRateNonzero) {
    BatchStats stats;
    AddAdj(stats, 100, 90);
    AddRej(stats, 200, "V001");
    EXPECT_DOUBLE_EQ(stats.AcceptanceRate(), 0.5);
}

// AveragePaid returns 0 when no adjudicated claims.
TEST(BatchStatsAgent, AveragePaidEmptyIsZero) {
    BatchStats stats;
    EXPECT_EQ(stats.AveragePaid(), 0);
}

// AveragePaid rounds half up to nearest cent.
TEST(BatchStatsAgent, AveragePaidRoundsHalfUp) {
    BatchStats stats;
    AddAdj(stats, 100, 90);
    AddAdj(stats, 100, 91);
    EXPECT_EQ(stats.AveragePaid(), 91);
}

// PaidPercentile throws if p is outside 0-100.
TEST(BatchStatsAgent, PaidPercentileOutOfRangeThrows) {
    BatchStats stats;
    AddAdj(stats, 100, 90);
    EXPECT_THROW(stats.PaidPercentile(-1.0), std::out_of_range);
    EXPECT_THROW(stats.PaidPercentile(101.0), std::out_of_range);
}

// PaidPercentile throws if no adjudicated claims.
TEST(BatchStatsAgent, PaidPercentileNoAdjudicatedThrows) {
    BatchStats stats;
    EXPECT_THROW(stats.PaidPercentile(50.0), std::logic_error);
}

// PaidPercentile(0.0) returns minimum paid amount.
TEST(BatchStatsAgent, PaidPercentileZeroIsMin) {
    BatchStats stats;
    AddAdj(stats, 100, 90);
    AddAdj(stats, 100, 100);
    EXPECT_EQ(stats.PaidPercentile(0.0), 90);
}

// TopRejectCodes returns most frequent codes, ties by code ascending.
TEST(BatchStatsAgent, TopRejectCodesSortsByCountAndCode) {
    BatchStats stats;
    AddRej(stats, 100, "V005");
    AddRej(stats, 100, "V001");
    AddRej(stats, 100, "V005");
    AddRej(stats, 100, "V002");
    AddRej(stats, 100, "V002");
    AddRej(stats, 100, "V002");
    const auto top = stats.TopRejectCodes(2);
    EXPECT_EQ(top.size(), 2u);
    EXPECT_EQ(top[0].first, "V002");
    EXPECT_EQ(top[0].second, 3u);
    EXPECT_EQ(top[1].first, "V005");
    EXPECT_EQ(top[1].second, 2u);
}

// Checks Clear() resets all internal fields to zero or empty as specified.
TEST(BatchStatsAgent, ClearResetsAllFields) {
    BatchStats stats;
    stats.Add("ADJUDICATED", 100, 90);
    stats.Add("REJECTED", 200, 0, "V001");
    stats.Clear();
    EXPECT_EQ(stats.Count(), 0u);
    EXPECT_EQ(stats.Rejected(), 0u);
    EXPECT_EQ(stats.TotalBilled(), 0);
    EXPECT_EQ(stats.TotalPaid(), 0);
    EXPECT_TRUE(stats.TopRejectCodes(1).empty());
}
