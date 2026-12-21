// Conversions between stored claims (ClaimRecord) and the section 4 messages,
// shared by the services so every one builds its outgoing messages the same way.
#pragma once

#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <vector>

#include "claim_store.h"
#include "messages.h"
#include "msmq.h"

namespace hc {

// Section 3 MSMQ labels.
inline constexpr const char* kLabelClaimReceived = "ClaimReceived";
inline constexpr const char* kLabelClaimValidated = "ClaimValidated";
inline constexpr const char* kLabelClaimResultPrefix = "ClaimResult:";

// The claim fields of a ClaimSubmit / ClaimReceived body, as a RECEIVED claim.
// Text fields are copied as they are (no trimming); received_utc = updated_utc = now.
ClaimRecord ClaimFromBody(const msg::ClaimBody& body, const std::string& correlation_id, std::int64_t now);

// The 85-byte claim part of a message. Throws std::length_error / std::invalid_argument
// (from msg::SetField) if a stored field does not fit its message field.
msg::ClaimBody BodyFromClaim(const ClaimRecord& claim);

// Whole messages (header + body), header correlation ID = claim.correlation_id.
std::vector<std::uint8_t> BuildClaimReceived(const ClaimRecord& claim, std::int64_t now);
std::vector<std::uint8_t> BuildClaimValidated(const ClaimRecord& claim, const PayerPlan& plan, std::int64_t now);
// A REJECTED result: money fields 0 (section 4.4).
std::vector<std::uint8_t> BuildRejectedResult(const ClaimRecord& claim, const std::string& reject_code,
                                              std::int64_t processed_utc, std::int64_t now);

// An ADJUDICATED result from the stored adjudication; processed_utc = adjudicated_utc.
std::vector<std::uint8_t> BuildAdjudicatedResult(const ClaimRecord& claim, const Adjudication& adjudication,
                                                 std::int64_t now);

// The claim a raw ClaimSubmit, ClaimReceived or ClaimValidated message is about, trimmed and
// upper-cased the way Intake stores it. nullopt if the envelope is not valid for one of
// those types, or the claim_id field is blank. Never throws.
std::optional<std::string> ClaimIdOf(std::span<const std::uint8_t> raw) noexcept;

// Section 3 properties for a message about this claim: label, correlation ID from the
// claim's GUID text, app-specific = msg_type. `body` must outlive the returned value.
OutgoingMessage MakeOutgoing(const std::vector<std::uint8_t>& body, std::string label, const ClaimRecord& claim,
                             msg::MsgType type);

}  // namespace hc
