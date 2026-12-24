add_library(hccommon STATIC
  messages.cpp
  util.cpp
  config.cpp
  defects.cpp
  logger.cpp
  sqlite_db.cpp
  claim_store.cpp
  claim_messages.cpp
  heartbeat.cpp
  message_loop.cpp
  msmq.cpp
  service_host.cpp
  batch_stats.cpp)   # utility class, not used by a service yet

target_include_directories(hccommon PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_options(hccommon PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(hccommon PUBLIC sqlite3 mqrt advapi32 ole32 rpcrt4)
