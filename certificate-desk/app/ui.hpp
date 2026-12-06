// Harbor Mutual Certificate Desk - the windows.
#pragma once

#include <windows.h>

#include <string>

#include "domain.hpp"

namespace cd {

int run_app(HINSTANCE inst, const Options& options, const std::wstring& app_dir);

}  // namespace cd
