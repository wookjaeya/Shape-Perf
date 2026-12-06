cmake_minimum_required(VERSION 3.20)
project(resdep_extract CXX)

# The extractor is written against the LLVM 18 C++ API.
find_package(LLVM REQUIRED CONFIG HINTS /usr/lib/llvm-18/lib/cmake/llvm)
message(STATUS "LLVM ${LLVM_PACKAGE_VERSION} from ${LLVM_DIR}")
if(NOT LLVM_VERSION_MAJOR EQUAL 18)
  message(FATAL_ERROR "LLVM 18 is required, found ${LLVM_PACKAGE_VERSION}")
endif()

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

add_executable(resdep-extract
  src/main.cpp
  src/render.cpp
  src/ptr.cpp
  src/value.cpp
  src/index.cpp
  src/sites.cpp
  src/globals.cpp
  src/symbols.cpp
  src/member.cpp
)

target_include_directories(resdep-extract SYSTEM PRIVATE ${LLVM_INCLUDE_DIRS})
separate_arguments(LLVM_DEFS NATIVE_COMMAND "${LLVM_DEFINITIONS}")
target_compile_definitions(resdep-extract PRIVATE ${LLVM_DEFS}
  RESDEP_LLVM_VERSION="${LLVM_PACKAGE_VERSION}")
target_compile_options(resdep-extract PRIVATE -Wall -Wextra -Wno-unused-parameter)
if(NOT LLVM_ENABLE_RTTI)
  target_compile_options(resdep-extract PRIVATE -fno-rtti)
endif()

if(LLVM_LINK_LLVM_DYLIB)
  target_link_libraries(resdep-extract PRIVATE LLVM)
else()
  llvm_map_components_to_libnames(RESDEP_LLVM_LIBS
    core irreader bitreader analysis passes scalaropts transformutils support)
  target_link_libraries(resdep-extract PRIVATE ${RESDEP_LLVM_LIBS})
endif()
