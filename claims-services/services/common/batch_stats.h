// Statistics over a batch of claim outcomes.
//
// A utility class no service uses yet (it is unit-tested in tests/test_agent_batch_stats*.cpp).
#pragma once

#include <cstdint>
#include <map>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace hc {

class BatchStats {
public:
    // status is "ADJUDICATED" or "REJECTED" (any case); a rejected claim needs its reject code
    // (e.g. "V005") and pays nothing. Throws std::invalid_argument on an unknown status, a negative
    // amount, a rejected claim with no code or with a payment, or paid more than billed.
    void Add(std::string_view status, std::int64_t billed_cents, std::int64_t paid_cents,
             std::string_view reject_code = {});

    std::size_t Count() const { return billed_.size(); }
    std::size_t Rejected() const { return rejected_; }
    std::int64_t TotalBilled() const { return total_billed_; }
    std::int64_t TotalPaid() const { return total_paid_; }

    // Share of claims adjudicated, 0.0 to 1.0; 0.0 for an empty batch.
    double AcceptanceRate() const;

    // Mean paid per adjudicated claim, rounded half up to the cent; 0 when none was adjudicated.
    std::int64_t AveragePaid() const;

    // The p-th percentile (0-100, nearest rank) of the paid amounts of adjudicated claims.
    // Throws std::out_of_range if p is outside 0-100, std::logic_error if none was adjudicated.
    std::int64_t PaidPercentile(double p) const;

    // The n most frequent reject codes, most frequent first; ties by code, ascending.
    std::vector<std::pair<std::string, std::size_t>> TopRejectCodes(std::size_t n) const;

    // "12 claims, 9 adjudicated (75.0%), billed 1234.56, paid 987.65"
    std::string Summary() const;

    void Clear();

private:
    std::vector<std::int64_t> billed_;
    std::vector<std::int64_t> paid_;  // adjudicated claims only
    std::map<std::string, std::size_t> reject_codes_;
    std::size_t rejected_ = 0;
    std::int64_t total_billed_ = 0;
    std::int64_t total_paid_ = 0;
};

}  // namespace hc
