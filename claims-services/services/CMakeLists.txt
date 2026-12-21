cmake_minimum_required(VERSION 3.25)
project(HarborClaimServices VERSION 0.6.0 LANGUAGES C CXX)

if(NOT WIN32)
  message(FATAL_ERROR "The Harbor services are Windows-only (Win32 SCM + MSMQ).")
endif()

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# Static CRT (/MT) so the executables have no VC++ redistributable dependency
# (needed for the Windows container image, DESIGN.md section 15).
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")

option(HC_BUILD_TESTS "Build the GoogleTest unit and integration tests" ON)
# Code coverage build (Coverage-Services.ps1): /PROFILE lets Microsoft.CodeCoverage.Console
# instrument the service executables, so a whole multi-process run can be measured.
option(HC_COVERAGE "Link with /PROFILE for code coverage instrumentation" OFF)
if(HC_COVERAGE)
    add_link_options(/PROFILE)
endif()

# All executables in one folder: build/<Config>/bin
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/bin)

add_compile_definitions(
  UNICODE _UNICODE WIN32_LEAN_AND_MEAN NOMINMAX _WIN32_WINNT=0x0A00
  HC_VERSION="${PROJECT_VERSION}")

# --- SQLite amalgamation (third-party code: no warnings-as-errors) ---------------
add_library(sqlite3 STATIC third_party/sqlite/sqlite3.c)
target_include_directories(sqlite3 PUBLIC third_party/sqlite)
target_compile_definitions(sqlite3 PRIVATE
  SQLITE_THREADSAFE=1
  SQLITE_DEFAULT_FOREIGN_KEYS=1
  SQLITE_OMIT_LOAD_EXTENSION
  SQLITE_DQS=0)
target_compile_options(sqlite3 PRIVATE /W0)

# --- Our code: strict warnings ---------------------------------------------------
set(HC_CXX_WARNINGS /W4 /WX /permissive- /utf-8 /EHsc /Zc:__cplusplus)

add_subdirectory(common)
add_subdirectory(intake)
add_subdirectory(validator)
add_subdirectory(adjudicator)
add_subdirectory(file_ingest)
add_subdirectory(tools)

if(HC_BUILD_TESTS)
  include(FetchContent)
  FetchContent_Declare(googletest
    URL https://github.com/google/googletest/archive/refs/tags/v1.18.0.zip
    URL_HASH SHA256=63b9c77751a5b8f492486005f67533fdc58682b67476fcb91650be5958d5195a
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE)
  set(INSTALL_GTEST OFF CACHE BOOL "" FORCE)
  set(BUILD_GMOCK OFF CACHE BOOL "" FORCE)
  FetchContent_MakeAvailable(googletest)

  enable_testing()
  add_subdirectory(tests)
endif()
