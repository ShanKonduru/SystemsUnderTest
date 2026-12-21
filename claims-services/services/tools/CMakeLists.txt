add_executable(hcqtool hcqtool.cpp)
target_compile_options(hcqtool PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(hcqtool PRIVATE hccommon)

add_executable(hc_host_probe host_probe.cpp)
target_compile_options(hc_host_probe PRIVATE ${HC_CXX_WARNINGS})
target_link_libraries(hc_host_probe PRIVATE hccommon)
