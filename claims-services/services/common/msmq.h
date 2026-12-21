// MSMQ wrapper over the C API (mq.h / mqrt.lib) - DESIGN.md sections 3 and 7.
//
// Every send sets the section 3 properties: raw byte body, body type
// VT_ARRAY | VT_UI1, label, 20-byte correlation ID and app-specific = msg_type.
#pragma once

#include <array>
#include <cstdint>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <vector>

struct ITransaction;

namespace hc {

class MsmqError : public std::runtime_error {
public:
    MsmqError(long hr, const std::string& context);
    long hr() const noexcept { return hr_; }

private:
    long hr_;
};

// PROPID_M_BODY_TYPE for every send: VT_ARRAY | VT_UI1 (0x2011), a byte array.
// This is what the MSMQ COM API (pywin32, used by the tests and the API) and
// .NET write for bytes, and the only byte type COM's MSMQMessage.Body can read
// back. VT_VECTOR | VT_UI1 (0x1011) delivers the same bytes, but reading .Body
// then fails with E_INVALIDARG. The body bytes are identical either way.
inline constexpr std::uint32_t kBodyTypeBytes = 0x2000 /*VT_ARRAY*/ | 0x11 /*VT_UI1*/;

using MsmqMessageId = std::array<std::uint8_t, 20>;
using MsmqCorrelation = std::array<std::uint8_t, 20>;

// "{lineage-guid}\uniquifier" form used by .NET and the MSMQ tools, without braces:
// "3f2a....-....\12345".
std::string FormatMessageId(const MsmqMessageId& id);

struct OutgoingMessage {
    std::span<const std::uint8_t> body;
    std::string label;
    MsmqCorrelation correlation_id{};
    std::uint32_t app_specific = 0;
};

struct ReceivedMessage {
    std::vector<std::uint8_t> body;
    std::string label;
    MsmqCorrelation correlation_id{};
    std::uint32_t app_specific = 0;
    std::uint32_t body_type = 0;
    MsmqMessageId id{};
    std::string IdText() const { return FormatMessageId(id); }
};

// An MSMQ internal transaction (MQBeginTransaction; no DTC needed).
// Aborts in the destructor unless Commit() or Abort() was called.
class MsmqTransaction {
public:
    MsmqTransaction();
    ~MsmqTransaction();
    MsmqTransaction(const MsmqTransaction&) = delete;
    MsmqTransaction& operator=(const MsmqTransaction&) = delete;

    void Commit();
    void Abort();
    bool active() const { return tx_ != nullptr; }
    ITransaction* get() const { return tx_; }

private:
    ITransaction* tx_ = nullptr;
};

enum class QueueAccess : unsigned long { Receive = 1, Send = 2, Peek = 32 };

class MsmqQueue {
public:
    // Opens a queue by path name, e.g. ".\private$\harbor.claims.intake".
    static MsmqQueue Open(const std::string& path, QueueAccess access);

    ~MsmqQueue();
    MsmqQueue(MsmqQueue&& other) noexcept;
    MsmqQueue& operator=(MsmqQueue&& other) noexcept;
    MsmqQueue(const MsmqQueue&) = delete;
    MsmqQueue& operator=(const MsmqQueue&) = delete;

    // Sends inside `tx`, or as a single-message transaction when tx is null
    // (all Harbor queues are transactional).
    void Send(const OutgoingMessage& message, MsmqTransaction* tx = nullptr);

    // Receives (removes) the next message. Returns nullopt on timeout.
    // With tx, the message returns to the queue if the transaction aborts.
    std::optional<ReceivedMessage> Receive(std::uint32_t timeout_ms, MsmqTransaction* tx = nullptr);

    // Reads the next message without removing it. Returns nullopt on timeout.
    std::optional<ReceivedMessage> Peek(std::uint32_t timeout_ms);

    const std::string& path() const { return path_; }

    // --- Queue administration (used by tests and tools) ---
    static bool Exists(const std::string& path);
    static void Create(const std::string& path, bool transactional, const std::string& label = {});
    static void Delete(const std::string& path);
    // Removes every message (receive loop, no transaction).
    static std::size_t Purge(const std::string& path);

private:
    MsmqQueue(void* handle, std::string path) : handle_(handle), path_(std::move(path)) {}
    std::optional<ReceivedMessage> ReceiveImpl(std::uint32_t timeout_ms, unsigned long action, MsmqTransaction* tx);

    void* handle_ = nullptr;  // QUEUEHANDLE
    std::string path_;
};

}  // namespace hc
