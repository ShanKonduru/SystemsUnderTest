// Statistics over a batch of claim outcomes. DEMO CLASS: see batch_stats.h.
#include "batch_stats.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <stdexcept>

#include "util.h"

namespace hc {

namespace {

std::string Money(std::int64_t cents) {
    char buf[32];
    std::snprintf(buf, sizeof buf, "%s%lld.%02lld", cents < 0 ? "-" : "",
                  static_cast<long long>(std::llabs(cents) / 100), static_cast<long long>(std::llabs(cents) % 100));
    return buf;
}

}  // namespace

void BatchStats::Add(std::string_view status, std::int64_t billed_cents, std::int64_t paid_cents,
                     std::string_view reject_code) {
    const std::string s = ToUpperAscii(Trim(status));
    if (billed_cents < 0 || paid_cents < 0) {
        throw std::invalid_argument("amounts cannot be negative");
    }
    if (s == "ADJUDICATED") {
        if (paid_cents > billed_cents) {
            throw std::invalid_argument("paid more than billed");
        }
        paid_.push_back(paid_cents);
        total_paid_ += paid_cents;
    } else if (s == "REJECTED") {
        if (reject_code.empty()) {
            throw std::invalid_argument("a rejected claim needs its reject code");
        }
        if (paid_cents != 0) {
            throw std::invalid_argument("a rejected claim pays nothing");
        }
        ++reject_codes_[ToUpperAscii(Trim(reject_code))];
        ++rejected_;
    } else {
        throw std::invalid_argument("unknown status: " + std::string(status));
    }
    billed_.push_back(billed_cents);
    total_billed_ += billed_cents;
}

double BatchStats::AcceptanceRate() const {
    if (billed_.empty()) {
        return 0.0;
    }
    return static_cast<double>(paid_.size()) / static_cast<double>(billed_.size());
}

std::int64_t BatchStats::AveragePaid() const {
    if (paid_.empty()) {
        return 0;
    }
    const auto n = static_cast<std::int64_t>(paid_.size());
    return (total_paid_ + n / 2) / n;
}

std::int64_t BatchStats::PaidPercentile(double p) const {
    if (!(p >= 0.0 && p <= 100.0)) {
        throw std::out_of_range("percentile must be between 0 and 100");
    }
    if (paid_.empty()) {
        throw std::logic_error("no adjudicated claims");
    }
    std::vector<std::int64_t> sorted = paid_;
    std::sort(sorted.begin(), sorted.end());
    if (p == 0.0) {
        return sorted.front();
    }
    const auto rank = static_cast<std::size_t>(std::ceil(p / 100.0 * static_cast<double>(sorted.size())));
    return sorted[rank - 1];
}

std::vector<std::pair<std::string, std::size_t>> BatchStats::TopRejectCodes(std::size_t n) const {
    std::vector<std::pair<std::string, std::size_t>> all(reject_codes_.begin(), reject_codes_.end());
    std::stable_sort(all.begin(), all.end(), [](const auto& a, const auto& b) { return a.second > b.second; });
    if (all.size() > n) {
        all.resize(n);
    }
    return all;
}

std::string BatchStats::Summary() const {
    char rate[16];
    std::snprintf(rate, sizeof rate, "%.1f", AcceptanceRate() * 100.0);
    return std::to_string(Count()) + " claims, " + std::to_string(paid_.size()) + " adjudicated (" + rate +
           "%), billed " + Money(total_billed_) + ", paid " + Money(total_paid_);
}

void BatchStats::Clear() {
    billed_.clear();
    paid_.clear();
    reject_codes_.clear();
    rejected_ = 0;
    total_billed_ = 0;
    total_paid_ = 0;
}

}  // namespace hc
