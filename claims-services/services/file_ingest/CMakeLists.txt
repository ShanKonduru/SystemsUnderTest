# ClaimFileIngestSvc (DESIGN.md section 6.4, step 13).
# The reader and the ingestor are a library so the unit tests can link them without the service host.
add_library(hcfileingest STATIC x12.cpp edi837.cpp digest.cpp ack.cpp ingestor.cpp)
target_include_directories(hcfileingest PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_options(hcfileingest PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(hcfileingest PUBLIC hccommon bcrypt)

add_executable(ClaimFileIngestSvc main.cpp)
target_compile_options(ClaimFileIngestSvc PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(ClaimFileIngestSvc PRIVATE hcfileingest)
