include(GoogleTest)

# Shared helpers for both test executables.
add_library(hctest_support INTERFACE)
target_include_directories(hctest_support INTERFACE ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_definitions(hctest_support INTERFACE
  HC_SCHEMA_SQL="${CMAKE_SOURCE_DIR}/../db/schema.sql"
  HC_SEED_SQL="${CMAKE_SOURCE_DIR}/../db/seed.sql")

# --- Unit tests: no MSMQ, no SCM, no admin rights; safe to run anywhere ----------
add_executable(hccommon_tests
  test_messages.cpp
  test_util.cpp
  test_config.cpp
  test_defects.cpp
  test_logger.cpp
  test_sqlite_db.cpp
  test_claim_store.cpp
  test_heartbeat.cpp
  test_service_host.cpp
  test_intake_handler.cpp
  test_claim_messages.cpp
  test_validator_rules.cpp
  test_validator_handler.cpp
  test_adjudicator_formula.cpp
  test_adjudicator_handler.cpp
  test_attempt_tracker.cpp
  test_edi837.cpp
  test_file_ingest.cpp
  test_fault_injector.cpp
  test_agent_batch_stats.cpp
  test_agent_batch_stats_2.cpp)
target_compile_options(hccommon_tests PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(hccommon_tests PRIVATE hccommon hcintake hcvalidator hcadjudicator hcfileingest hctest_support GTest::gtest_main)
gtest_discover_tests(hccommon_tests
  DISCOVERY_MODE PRE_TEST
  PROPERTIES LABELS unit TIMEOUT 60)

# --- Integration tests: need the local MSMQ service ---------------------------------
add_executable(hccommon_msmq_tests test_msmq.cpp test_message_loop.cpp test_file_ingest_msmq.cpp)
target_compile_options(hccommon_msmq_tests PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(hccommon_msmq_tests PRIVATE hccommon hcfileingest hctest_support GTest::gtest_main)
gtest_discover_tests(hccommon_msmq_tests
  DISCOVERY_MODE PRE_TEST
  PROPERTIES LABELS "integration;msmq" TIMEOUT 60)
