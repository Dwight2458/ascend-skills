#ifndef __OP_NAME_SNAKE___KERNEL_TILING_H
#define __OP_NAME_SNAKE___KERNEL_TILING_H

#include <cstdint>

#include "kernel_tiling/kernel_tiling.h"

struct __OP_NAME_CAMEL__TilingData {
    uint64_t localMemSize;
    AscendC::tiling::TCubeTiling cubeTilingData;
};

#endif  // __OP_NAME_SNAKE___KERNEL_TILING_H
