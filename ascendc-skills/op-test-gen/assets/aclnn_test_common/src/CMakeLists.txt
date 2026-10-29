# CMakeLists.txt — AclNNInvocation test project
# Replace {{PROJECT_NAME}} with the actual executable name, e.g. execute_layer_norm_op

cmake_minimum_required(VERSION 3.5.1)

project({{PROJECT_NAME}})

add_compile_options(-std=c++11)

set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "../output")
set(CMAKE_LIBRARY_OUTPUT_DIRECTORY "../output")

set(INC_PATH $ENV{DDK_PATH})

if (NOT DEFINED ENV{DDK_PATH})
    set(INC_PATH "/usr/local/Ascend/ascend-toolkit/latest")
    message(STATUS "set default INC_PATH: ${INC_PATH}")
else ()
    message(STATUS "env INC_PATH: ${INC_PATH}")
endif()

# msopgen 安装到 vendors/customize/
file(GLOB CUST_VENDOR_DIRS "${INC_PATH}/opp/vendors/customize/op_api")
foreach(VENDOR_DIR ${CUST_VENDOR_DIRS})
    list(APPEND CUST_INC_DIRS "${VENDOR_DIR}/include")
    list(APPEND CUST_LIB_DIRS "${VENDOR_DIR}/lib")
endforeach()
# 兜底：如果没有探测到，使用 customize 默认值
if(NOT CUST_VENDOR_DIRS)
    set(CUST_INC_DIRS "${INC_PATH}/opp/vendors/customize/op_api/include")
    set(CUST_LIB_DIRS "${INC_PATH}/opp/vendors/customize/op_api/lib")
endif()

set(LIB_PATH $ENV{NPU_HOST_LIB})

if (NOT DEFINED ENV{NPU_HOST_LIB})
    set(LIB_PATH "/usr/local/Ascend/ascend-toolkit/latest/aarch64-linux/lib64/")
    message(STATUS "set default LIB_PATH: ${LIB_PATH}")
else ()
    message(STATUS "env LIB_PATH: ${LIB_PATH}")
endif()

include_directories(
    ${INC_PATH}/include
    ${INC_PATH}/runtime/include
    ${INC_PATH}/atc/include
    ../inc
    ${CUST_INC_DIRS}
)

link_directories(
    ${LIB_PATH}
    ${CUST_LIB_DIRS}
)

add_executable({{PROJECT_NAME}}
    main.cpp
    common.cpp
)

target_link_libraries({{PROJECT_NAME}}
    ascendcl
    cust_opapi
    nnopbase
    stdc++
)

install(TARGETS {{PROJECT_NAME}} DESTINATION ${CMAKE_RUNTIME_OUTPUT_DIRECTORY})
