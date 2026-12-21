// Unit tests for the parts of service_host.h that need no SCM or admin rights.
// Running under the SCM and console Ctrl+Break are covered by the Python
// integration tests (tests/integration/test_host_probe.py).
#include <gtest/gtest.h>

#include <chrono>
#include <thread>

#include "service_host.h"

using namespace hc;

TEST(HostArgs, DefaultIsServiceMode) {
    const auto a = ParseHostArgs({});
    EXPECT_EQ(a.mode, HostMode::Service);
    EXPECT_FALSE(a.config_path);
}

TEST(HostArgs, Modes) {
    EXPECT_EQ(ParseHostArgs({"--console"}).mode, HostMode::Console);
    EXPECT_EQ(ParseHostArgs({"-c"}).mode, HostMode::Console);
    EXPECT_EQ(ParseHostArgs({"--INSTALL"}).mode, HostMode::Install);
    EXPECT_EQ(ParseHostArgs({"--uninstall"}).mode, HostMode::Uninstall);
    EXPECT_EQ(ParseHostArgs({"--help"}).mode, HostMode::Help);
    EXPECT_EQ(ParseHostArgs({"/?"}).mode, HostMode::Help);
}

TEST(HostArgs, ConfigPath) {
    const auto a = ParseHostArgs({"--console", "--config", "C:\\x\\config.ini"});
    EXPECT_EQ(a.mode, HostMode::Console);
    EXPECT_EQ(a.config_path, "C:\\x\\config.ini");
    EXPECT_EQ(ParseHostArgs({"--config", "a.ini", "--console"}).config_path, "a.ini");
}

TEST(HostArgs, Errors) {
    EXPECT_THROW(ParseHostArgs({"--console", "--install"}), std::invalid_argument);
    EXPECT_THROW(ParseHostArgs({"--config"}), std::invalid_argument);
    EXPECT_THROW(ParseHostArgs({"--config", ""}), std::invalid_argument);
    EXPECT_THROW(ParseHostArgs({"--bogus"}), std::invalid_argument);
    EXPECT_THROW(ParseHostArgs({"console"}), std::invalid_argument);
}

TEST(HostArgs, RepeatedSameModeIsFine) { EXPECT_EQ(ParseHostArgs({"--console", "-c"}).mode, HostMode::Console); }

TEST(HostArgs, UsageMentionsEveryMode) {
    const auto u = HostUsage("ClaimIntakeSvc.exe");
    for (const char* s : {"--console", "--install", "--uninstall", "--config"}) {
        EXPECT_NE(u.find(s), std::string::npos) << s;
    }
}

TEST(StopSignal, StartsClear) {
    StopSignal s;
    EXPECT_FALSE(s.Requested());
    EXPECT_FALSE(s.WaitFor(0));
}

TEST(StopSignal, RequestIsSticky) {
    StopSignal s;
    s.Request();
    EXPECT_TRUE(s.Requested());
    EXPECT_TRUE(s.WaitFor(0));
    EXPECT_TRUE(s.Requested());  // manual reset: stays set
}

TEST(StopSignal, WakesWaiterFromAnotherThread) {
    StopSignal s;
    const auto start = std::chrono::steady_clock::now();
    std::thread t([&] {
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        s.Request();
    });
    EXPECT_TRUE(s.WaitFor(5000));
    t.join();
    EXPECT_LT(std::chrono::steady_clock::now() - start, std::chrono::seconds(2));
}

TEST(StopSignal, WaitTimesOut) {
    StopSignal s;
    const auto start = std::chrono::steady_clock::now();
    EXPECT_FALSE(s.WaitFor(50));
    EXPECT_GE(std::chrono::steady_clock::now() - start, std::chrono::milliseconds(40));
}

// --- Several instances on one queue (DESIGN.md section 7, "Concurrency") ---------------

TEST(HostArgs, InstanceDefaultsToOne) { EXPECT_EQ(ParseHostArgs({"--console"}).instance, 1); }

TEST(HostArgs, Instance) {
    EXPECT_EQ(ParseHostArgs({"--console", "--instance", "2"}).instance, 2);
    EXPECT_EQ(ParseHostArgs({"--instance", "99", "--install"}).instance, 99);
    EXPECT_EQ(ParseHostArgs({"--INSTANCE", "1", "-c"}).instance, 1);
}

TEST(HostArgs, InstanceErrors) {
    for (const char* bad : {"0", "100", "-1", "x", "2a", "", " 2", "007"}) {
        EXPECT_THROW(ParseHostArgs({"--console", "--instance", bad}), std::invalid_argument) << "'" << bad << "'";
    }
    EXPECT_THROW(ParseHostArgs({"--console", "--instance"}), std::invalid_argument);
}

TEST(HostArgs, UsageMentionsInstance) { EXPECT_NE(HostUsage("x.exe").find("--instance"), std::string::npos); }

TEST(Instance, FirstInstanceIsTheServiceItself) {
    const ServiceInfo base{"HarborClaimValidator", "Harbor Claim Validator", "desc", "Validator"};
    const auto one = InstanceInfo(base, 1);
    EXPECT_EQ(one.name, "HarborClaimValidator");
    EXPECT_EQ(one.display_name, "Harbor Claim Validator");
    EXPECT_EQ(InstanceName("Validator", 1), "Validator");
}

TEST(Instance, LaterInstancesGetTheirOwnNamesButShareTheShortName) {
    const ServiceInfo base{"HarborClaimValidator", "Harbor Claim Validator", "desc", "Validator"};
    const auto two = InstanceInfo(base, 2);
    EXPECT_EQ(two.name, "HarborClaimValidator_2");
    EXPECT_EQ(two.display_name, "Harbor Claim Validator #2");
    EXPECT_EQ(two.description, "desc");
    EXPECT_EQ(two.short_name, "Validator");  // Event Log source, claim_events.service, attempt counts
    EXPECT_EQ(InstanceName("Validator", 2), "Validator-2");  // heartbeat row and log file
    EXPECT_EQ(InstanceName("Intake", 99), "Intake-99");
}

TEST(Instance, OutOfRange) {
    const ServiceInfo base{"a", "b", "c", "d"};
    EXPECT_THROW(InstanceInfo(base, 0), std::invalid_argument);
    EXPECT_THROW(InstanceInfo(base, kMaxInstance + 1), std::invalid_argument);
    EXPECT_THROW(InstanceName("d", 0), std::invalid_argument);
}

TEST(Instance, WorkerContextNamesTheInstance) {
    const ServiceInfo base{"HarborClaimIntake", "x", "y", "Intake"};
    StopSignal stop;
    WorkerContext first{base, "c.ini", true, stop};
    EXPECT_EQ(first.instance_name(), "Intake");
    WorkerContext third{base, "c.ini", true, stop, 3};
    EXPECT_EQ(third.instance_name(), "Intake-3");
}

// --- Recovery (section 11): what --install tells the SCM to do when a service fails ---------

TEST(Recovery, RestartsTwiceQuicklyThenEvery30Seconds) {
    const auto p = DefaultRecoveryPolicy();
    EXPECT_EQ(p.restart_delays_ms, (std::vector<unsigned long>{5'000, 5'000, 30'000}));
    EXPECT_EQ(p.reset_period_sec, 86'400u) << "failures are forgotten after a day";
    EXPECT_TRUE(p.on_non_crash_failures) << "a fatal error exit counts, not only a crash";
}
