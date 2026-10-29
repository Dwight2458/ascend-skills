#include <iostream>
#include <vector>
#include <sstream>
#include <algorithm>
#include <cctype>
#include <cstdint>
#include <cstring>
#include "acl/acl.h"
#include "aclnnop/aclnn_add.h"

int main(int argc, char* argv[]) {
    std::string shapeStr = "[1024,1024]";
    if (argc > 1) shapeStr = argv[1];

    std::string dtypeStr = "float16";
    if (argc > 2) dtypeStr = argv[2];
    std::transform(dtypeStr.begin(), dtypeStr.end(), dtypeStr.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

    int deviceId = 0;
    if (argc > 3) deviceId = std::stoi(argv[3]);

    shapeStr.erase(std::remove_if(shapeStr.begin(), shapeStr.end(), [](char c) { return c == '[' || c == ']'; }), shapeStr.end());

    std::vector<int64_t> shape;
    std::stringstream ss(shapeStr);
    std::string token;
    while (std::getline(ss, token, ',')) {
        shape.push_back(std::stoll(token));
    }
    if (shape.empty()) {
        std::cerr << "shape must not be empty" << std::endl;
        return 1;
    }

    size_t dtypeSize = 0;
    aclDataType aclDtype = ACL_FLOAT16;
    if (dtypeStr == "float16" || dtypeStr == "fp16") {
        dtypeSize = 2;
        aclDtype = ACL_FLOAT16;
    } else if (dtypeStr == "float32" || dtypeStr == "fp32") {
        dtypeSize = 4;
        aclDtype = ACL_FLOAT;
    } else {
        std::cerr << "unsupported dtype: " << dtypeStr << " (supported: float16, float32)" << std::endl;
        return 1;
    }

    aclError ret = aclInit(nullptr);
    if (ret != ACL_SUCCESS) {
        std::cerr << "aclInit failed" << std::endl;
        return 1;
    }

    ret = aclrtSetDevice(deviceId);
    if (ret != ACL_SUCCESS) {
        aclFinalize();
        return 1;
    }

    aclrtStream stream = nullptr;
    ret = aclrtCreateStream(&stream);
    if (ret != ACL_SUCCESS) {
        aclrtResetDevice(deviceId);
        aclFinalize();
        return 1;
    }

    int64_t totalElems = 1;
    for (auto s : shape) totalElems *= s;
    if (totalElems <= 0) {
        std::cerr << "shape element count must be positive" << std::endl;
        aclrtDestroyStream(stream);
        aclrtResetDevice(deviceId);
        aclFinalize();
        return 1;
    }

    void* xDev = nullptr;
    void* yDev = nullptr;
    void* zDev = nullptr;
    aclTensor* xTensor = nullptr;
    aclTensor* yTensor = nullptr;
    aclTensor* zTensor = nullptr;
    aclScalar* alpha = nullptr;
    void* workspace = nullptr;

    auto cleanup = [&]() {
        if (alpha) aclDestroyScalar(alpha);
        if (xTensor) aclDestroyTensor(xTensor);
        if (yTensor) aclDestroyTensor(yTensor);
        if (zTensor) aclDestroyTensor(zTensor);
        if (workspace) aclrtFree(workspace);
        if (xDev) aclrtFree(xDev);
        if (yDev) aclrtFree(yDev);
        if (zDev) aclrtFree(zDev);
        if (stream) aclrtDestroyStream(stream);
        aclrtResetDevice(deviceId);
        aclFinalize();
    };

    const size_t bufferBytes = static_cast<size_t>(totalElems) * dtypeSize;
    if (aclrtMalloc(&xDev, bufferBytes, ACL_MEM_MALLOC_HUGE_FIRST) != ACL_SUCCESS ||
        aclrtMalloc(&yDev, bufferBytes, ACL_MEM_MALLOC_HUGE_FIRST) != ACL_SUCCESS ||
        aclrtMalloc(&zDev, bufferBytes, ACL_MEM_MALLOC_HUGE_FIRST) != ACL_SUCCESS) {
        std::cerr << "aclrtMalloc failed" << std::endl;
        cleanup();
        return 1;
    }

    std::vector<uint8_t> xHost(bufferBytes);
    std::vector<uint8_t> yHost(bufferBytes);
    if (dtypeSize == 2) {
        uint16_t xValue = 0x3C00;  // fp16 1.0
        uint16_t yValue = 0x4000;  // fp16 2.0
        for (int64_t i = 0; i < totalElems; ++i) {
            std::memcpy(xHost.data() + i * dtypeSize, &xValue, dtypeSize);
            std::memcpy(yHost.data() + i * dtypeSize, &yValue, dtypeSize);
        }
    } else {
        float xValue = 1.0f;
        float yValue = 2.0f;
        for (int64_t i = 0; i < totalElems; ++i) {
            std::memcpy(xHost.data() + i * dtypeSize, &xValue, dtypeSize);
            std::memcpy(yHost.data() + i * dtypeSize, &yValue, dtypeSize);
        }
    }

    if (aclrtMemcpy(xDev, bufferBytes, xHost.data(), bufferBytes, ACL_MEMCPY_HOST_TO_DEVICE) != ACL_SUCCESS ||
        aclrtMemcpy(yDev, bufferBytes, yHost.data(), bufferBytes, ACL_MEMCPY_HOST_TO_DEVICE) != ACL_SUCCESS) {
        std::cerr << "aclrtMemcpy host to device failed" << std::endl;
        cleanup();
        return 1;
    }

    std::vector<int64_t> strides(shape.size(), 1);
    for (int64_t i = static_cast<int64_t>(shape.size()) - 2; i >= 0; --i) {
        strides[static_cast<size_t>(i)] = strides[static_cast<size_t>(i + 1)] * shape[static_cast<size_t>(i + 1)];
    }

    xTensor = aclCreateTensor(shape.data(), shape.size(), aclDtype, strides.data(), 0, aclFormat::ACL_FORMAT_ND, shape.data(), shape.size(), xDev);
    yTensor = aclCreateTensor(shape.data(), shape.size(), aclDtype, strides.data(), 0, aclFormat::ACL_FORMAT_ND, shape.data(), shape.size(), yDev);
    zTensor = aclCreateTensor(shape.data(), shape.size(), aclDtype, strides.data(), 0, aclFormat::ACL_FORMAT_ND, shape.data(), shape.size(), zDev);
    if (xTensor == nullptr || yTensor == nullptr || zTensor == nullptr) {
        std::cerr << "aclCreateTensor failed" << std::endl;
        cleanup();
        return 1;
    }

    float alphaValue = 1.0f;
    alpha = aclCreateScalar(&alphaValue, ACL_FLOAT);
    if (alpha == nullptr) {
        std::cerr << "aclCreateScalar failed" << std::endl;
        cleanup();
        return 1;
    }

    uint64_t workspaceSize = 0;
    aclOpExecutor* executor = nullptr;

    aclnnStatus aclnnRet = aclnnAddGetWorkspaceSize(xTensor, yTensor, alpha, zTensor, &workspaceSize, &executor);
    if (aclnnRet != ACL_SUCCESS) {
        std::cerr << "aclnnAddGetWorkspaceSize failed: " << aclnnRet << std::endl;
        cleanup();
        return 1;
    }

    if (workspaceSize > 0) {
        if (aclrtMalloc(&workspace, workspaceSize, ACL_MEM_MALLOC_HUGE_FIRST) != ACL_SUCCESS) {
            std::cerr << "aclrtMalloc workspace failed" << std::endl;
            cleanup();
            return 1;
        }
    }

    aclnnRet = aclnnAdd(workspace, workspaceSize, executor, stream);

    aclrtSynchronizeStream(stream);

    std::cout << "RESULT: status=" << (aclnnRet == ACL_SUCCESS ? "OK" : "FAIL")
              << " shape=[" << shapeStr << "] dtype=" << dtypeStr
              << " device_id=" << deviceId << std::endl;

    cleanup();

    return (aclnnRet == ACL_SUCCESS) ? 0 : 1;
}
