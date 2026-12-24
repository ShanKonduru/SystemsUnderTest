#include "msmq.h"

#include <windows.h>
#include <transact.h>
#include <mq.h>

#include <cstdio>
#include <cstring>

#include "messages.h"
#include "util.h"

namespace hc {

namespace {

constexpr std::size_t kLabelChars = MQ_MAX_MSG_LABEL_LEN + 1;     // receive buffer
constexpr std::size_t kMaxLabelChars = MQ_MAX_MSG_LABEL_LEN - 1;  // longest label MSMQ accepts
constexpr std::size_t kInitialBodyBytes = 4096;

std::string HrText(HRESULT hr) {
    char buf[16];
    std::snprintf(buf, sizeof(buf), "0x%08lX", static_cast<unsigned long>(hr));
    // MSMQ errors (0xC00E....) have no system message text; name the common ones.
    switch (hr) {
        case MQ_ERROR_QUEUE_NOT_FOUND: return std::string("queue not found (") + buf + ")";
        case MQ_ERROR_QUEUE_EXISTS: return std::string("queue already exists (") + buf + ")";
        case MQ_ERROR_ACCESS_DENIED: return std::string("access denied (") + buf + ")";
        case MQ_ERROR_SERVICE_NOT_AVAILABLE: return std::string("MSMQ service not available (") + buf + ")";
        case MQ_ERROR_TRANSACTION_USAGE: return std::string("transaction usage error (") + buf + ")";
        case MQ_ERROR_ILLEGAL_FORMATNAME: return std::string("illegal format name (") + buf + ")";
        case MQ_ERROR_ILLEGAL_QUEUE_PATHNAME: return std::string("illegal queue path name (") + buf + ")";
        case MQ_ERROR_PROPERTY: return std::string("invalid message property (") + buf + ")";
        default: return buf;
    }
}

std::wstring FormatNameFor(const std::string& path) {
    const std::wstring wpath = Utf8ToWide(path);
    std::wstring buf(256, L'\0');
    DWORD len = static_cast<DWORD>(buf.size());
    HRESULT hr = MQPathNameToFormatName(wpath.c_str(), buf.data(), &len);
    if (hr == MQ_ERROR_FORMATNAME_BUFFER_TOO_SMALL) {
        buf.assign(len, L'\0');
        hr = MQPathNameToFormatName(wpath.c_str(), buf.data(), &len);
    }
    if (FAILED(hr)) throw MsmqError(hr, "resolve queue " + path);
    buf.resize(wcslen(buf.c_str()));
    return buf;
}

}  // namespace

MsmqError::MsmqError(long hr, const std::string& context)
    : std::runtime_error(context + ": " + HrText(hr)), hr_(hr) {}

std::string FormatMessageId(const MsmqMessageId& id) {
    msg::MsmqCorrelationId guid{};
    std::memcpy(guid.data(), id.data(), 16);
    std::uint32_t uniquifier = 0;
    std::memcpy(&uniquifier, id.data() + 16, sizeof(uniquifier));
    return msg::CorrelationIdFromMsmq(guid) + "\\" + std::to_string(uniquifier);
}

// --- MsmqTransaction ------------------------------------------------------------

MsmqTransaction::MsmqTransaction() {
    const HRESULT hr = MQBeginTransaction(&tx_);
    if (FAILED(hr)) throw MsmqError(hr, "MQBeginTransaction");
}

MsmqTransaction::~MsmqTransaction() {
    if (tx_) {
        tx_->Abort(nullptr, FALSE, FALSE);
        tx_->Release();
    }
}

void MsmqTransaction::Commit() {
    if (!tx_) throw std::logic_error("MSMQ transaction already finished");
    const HRESULT hr = tx_->Commit(FALSE, 0, 0);
    tx_->Release();
    tx_ = nullptr;
    if (FAILED(hr)) throw MsmqError(hr, "commit MSMQ transaction");
}

void MsmqTransaction::Abort() {
    if (!tx_) return;
    const HRESULT hr = tx_->Abort(nullptr, FALSE, FALSE);
    tx_->Release();
    tx_ = nullptr;
    if (FAILED(hr)) throw MsmqError(hr, "abort MSMQ transaction");
}

// --- MsmqQueue --------------------------------------------------------------------

MsmqQueue MsmqQueue::Open(const std::string& path, QueueAccess access) {
    const std::wstring fmt = FormatNameFor(path);
    QUEUEHANDLE h = nullptr;
    const HRESULT hr = MQOpenQueue(fmt.c_str(), static_cast<DWORD>(access), MQ_DENY_NONE, &h);
    if (FAILED(hr)) throw MsmqError(hr, "open queue " + path);
    return MsmqQueue(h, path);
}

MsmqQueue::~MsmqQueue() {
    if (handle_) MQCloseQueue(static_cast<QUEUEHANDLE>(handle_));
}

MsmqQueue::MsmqQueue(MsmqQueue&& other) noexcept : handle_(other.handle_), path_(std::move(other.path_)) {
    other.handle_ = nullptr;
}

MsmqQueue& MsmqQueue::operator=(MsmqQueue&& other) noexcept {
    if (this != &other) {
        if (handle_) MQCloseQueue(static_cast<QUEUEHANDLE>(handle_));
        handle_ = other.handle_;
        path_ = std::move(other.path_);
        other.handle_ = nullptr;
    }
    return *this;
}

void MsmqQueue::Send(const OutgoingMessage& m, MsmqTransaction* tx) {
    std::wstring label = Utf8ToWide(m.label);
    // MQ_MAX_MSG_LABEL_LEN (250) includes the terminating NUL: 250 characters fail
    // with MQ_ERROR_PROPERTY, so long labels are cut to 249.
    if (label.size() > kMaxLabelChars) label.resize(kMaxLabelChars);
    MsmqCorrelation correlation = m.correlation_id;

    MSGPROPID ids[5];
    MQPROPVARIANT vals[5];
    HRESULT status[5];

    ids[0] = PROPID_M_BODY;
    vals[0].vt = VT_VECTOR | VT_UI1;
    vals[0].caub.pElems = const_cast<UCHAR*>(m.body.data());
    vals[0].caub.cElems = static_cast<ULONG>(m.body.size());

    ids[1] = PROPID_M_BODY_TYPE;
    vals[1].vt = VT_UI4;
    vals[1].ulVal = kBodyTypeBytes;

    ids[2] = PROPID_M_LABEL;
    vals[2].vt = VT_LPWSTR;
    vals[2].pwszVal = label.data();

    ids[3] = PROPID_M_CORRELATIONID;
    vals[3].vt = VT_VECTOR | VT_UI1;
    vals[3].caub.pElems = correlation.data();
    vals[3].caub.cElems = static_cast<ULONG>(correlation.size());

    ids[4] = PROPID_M_APPSPECIFIC;
    vals[4].vt = VT_UI4;
    vals[4].ulVal = m.app_specific;

    MQMSGPROPS props{5, ids, vals, status};
    ITransaction* t = tx ? tx->get() : MQ_SINGLE_MESSAGE;
    if (tx && !t) throw std::logic_error("send with a finished MSMQ transaction");
    const HRESULT hr = MQSendMessage(static_cast<QUEUEHANDLE>(handle_), &props, t);
    if (FAILED(hr)) throw MsmqError(hr, "send to " + path_);
}

std::optional<ReceivedMessage> MsmqQueue::Receive(std::uint32_t timeout_ms, MsmqTransaction* tx) {
    if (tx && !tx->get()) throw std::logic_error("receive with a finished MSMQ transaction");
    return ReceiveImpl(timeout_ms, MQ_ACTION_RECEIVE, tx);
}

std::optional<ReceivedMessage> MsmqQueue::Peek(std::uint32_t timeout_ms) {
    return ReceiveImpl(timeout_ms, MQ_ACTION_PEEK_CURRENT, nullptr);
}

std::optional<ReceivedMessage> MsmqQueue::ReceiveImpl(std::uint32_t timeout_ms, unsigned long action,
                                                      MsmqTransaction* tx) {
    ReceivedMessage out;
    out.body.resize(kInitialBodyBytes);
    std::wstring label(kLabelChars, L'\0');

    for (;;) {
        MSGPROPID ids[8];
        MQPROPVARIANT vals[8];
        HRESULT status[8];

        ids[0] = PROPID_M_BODY;
        vals[0].vt = VT_VECTOR | VT_UI1;
        vals[0].caub.pElems = out.body.data();
        vals[0].caub.cElems = static_cast<ULONG>(out.body.size());

        ids[1] = PROPID_M_BODY_SIZE;
        vals[1].vt = VT_UI4;

        ids[2] = PROPID_M_LABEL;
        vals[2].vt = VT_LPWSTR;
        vals[2].pwszVal = label.data();

        ids[3] = PROPID_M_LABEL_LEN;
        vals[3].vt = VT_UI4;
        vals[3].ulVal = static_cast<ULONG>(label.size());

        ids[4] = PROPID_M_CORRELATIONID;
        vals[4].vt = VT_VECTOR | VT_UI1;
        vals[4].caub.pElems = out.correlation_id.data();
        vals[4].caub.cElems = static_cast<ULONG>(out.correlation_id.size());

        ids[5] = PROPID_M_APPSPECIFIC;
        vals[5].vt = VT_UI4;

        ids[6] = PROPID_M_BODY_TYPE;
        vals[6].vt = VT_UI4;

        ids[7] = PROPID_M_MSGID;
        vals[7].vt = VT_VECTOR | VT_UI1;
        vals[7].caub.pElems = out.id.data();
        vals[7].caub.cElems = static_cast<ULONG>(out.id.size());

        MQMSGPROPS props{8, ids, vals, status};
        // Peek must not use a transaction; a plain receive uses none (MQ_NO_TRANSACTION).
        ITransaction* t = tx ? tx->get() : MQ_NO_TRANSACTION;
        const HRESULT hr = MQReceiveMessage(static_cast<QUEUEHANDLE>(handle_), timeout_ms, action, &props,
                                            nullptr, nullptr, nullptr, t);
        if (hr == MQ_ERROR_IO_TIMEOUT) return std::nullopt;
        if (hr == MQ_ERROR_BUFFER_OVERFLOW) {
            // The message stays in the queue; retry with a buffer of the reported size.
            out.body.resize(vals[1].ulVal);
            continue;
        }
        if (FAILED(hr)) throw MsmqError(hr, std::string(action == MQ_ACTION_RECEIVE ? "receive from " : "peek ") + path_);

        out.body.resize(vals[1].ulVal);
        const ULONG label_len = vals[3].ulVal;  // includes the terminating NUL
        out.label = WideToUtf8(std::wstring_view(label.c_str(), label_len ? label_len - 1 : 0));
        out.app_specific = vals[5].ulVal;
        out.body_type = vals[6].ulVal;
        return out;
    }
}

bool MsmqQueue::Exists(const std::string& path) {
    try {
        FormatNameFor(path);
        return true;
    } catch (const MsmqError& e) {
        if (e.hr() == MQ_ERROR_QUEUE_NOT_FOUND) return false;
        throw;
    }
}

void MsmqQueue::Create(const std::string& path, bool transactional, const std::string& label) {
    std::wstring wpath = Utf8ToWide(path);
    std::wstring wlabel = Utf8ToWide(label.empty() ? path : label);

    QUEUEPROPID ids[3];
    MQPROPVARIANT vals[3];
    HRESULT status[3];
    ids[0] = PROPID_Q_PATHNAME;
    vals[0].vt = VT_LPWSTR;
    vals[0].pwszVal = wpath.data();
    ids[1] = PROPID_Q_TRANSACTION;
    vals[1].vt = VT_UI1;
    vals[1].bVal = transactional ? MQ_TRANSACTIONAL : MQ_TRANSACTIONAL_NONE;
    ids[2] = PROPID_Q_LABEL;
    vals[2].vt = VT_LPWSTR;
    vals[2].pwszVal = wlabel.data();

    MQQUEUEPROPS props{3, ids, vals, status};
    wchar_t fmt[256];
    DWORD len = 256;
    const HRESULT hr = MQCreateQueue(nullptr, &props, fmt, &len);
    if (FAILED(hr)) throw MsmqError(hr, "create queue " + path);
}

void MsmqQueue::Delete(const std::string& path) {
    const std::wstring fmt = FormatNameFor(path);
    const HRESULT hr = MQDeleteQueue(fmt.c_str());
    if (FAILED(hr)) throw MsmqError(hr, "delete queue " + path);
}

std::size_t MsmqQueue::Purge(const std::string& path) {
    auto q = Open(path, QueueAccess::Receive);
    std::size_t n = 0;
    while (q.Receive(0)) ++n;
    return n;
}

}  // namespace hc
