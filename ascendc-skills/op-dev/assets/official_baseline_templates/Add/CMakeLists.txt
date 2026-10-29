cmake_minimum_required(VERSION 3.16)
project(official_add_baseline)

set(CMAKE_CXX_STANDARD 11)

if(DEFINED ENV{ASCEND_HOME_PATH})
    set(ASCEND_PATH $ENV{ASCEND_HOME_PATH})
else()
    set(ASCEND_PATH "/usr/local/Ascend/ascend-toolkit/latest")
endif()

include_directories(${ASCEND_PATH}/include)
link_directories(${ASCEND_PATH}/lib64)

add_executable(official_add_baseline
    main.cpp
)

target_link_libraries(official_add_baseline
    ascendcl
    acl_op_compiler
    nnopbase
    opapi_math
)