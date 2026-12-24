# ClaimAdjudicatorSvc (DESIGN.md section 6.3).
# Formula and handler are a library so the unit tests can link them without the service host.
add_library(hcadjudicator STATIC formula.cpp adjudicator_handler.cpp)
target_include_directories(hcadjudicator PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_options(hcadjudicator PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(hcadjudicator PUBLIC hccommon)

add_executable(ClaimAdjudicatorSvc main.cpp)
target_compile_options(ClaimAdjudicatorSvc PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(ClaimAdjudicatorSvc PRIVATE hcadjudicator)
