# ClaimIntakeSvc (DESIGN.md section 6.1).
# The handler is a library so the unit tests can link it without the service host.
add_library(hcintake STATIC intake_handler.cpp)
target_include_directories(hcintake PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_options(hcintake PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(hcintake PUBLIC hccommon)

add_executable(ClaimIntakeSvc main.cpp)
target_compile_options(ClaimIntakeSvc PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(ClaimIntakeSvc PRIVATE hcintake)
