# ClaimValidatorSvc (DESIGN.md section 6.2).
# Rules and handler are a library so the unit tests can link them without the service host.
add_library(hcvalidator STATIC rules.cpp validator_handler.cpp)
target_include_directories(hcvalidator PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_options(hcvalidator PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(hcvalidator PUBLIC hccommon)

add_executable(ClaimValidatorSvc main.cpp)
target_compile_options(ClaimValidatorSvc PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(ClaimValidatorSvc PRIVATE hcvalidator)
