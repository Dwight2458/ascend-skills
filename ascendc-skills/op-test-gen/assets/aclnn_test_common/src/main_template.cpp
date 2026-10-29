#include "common.h"
#include <aclnn_{{op_name_lower}}.h>

// ============ Agent 填写区：算子参数结构体 ============
struct OpParams {
    std::vector<int64_t> shape;
    aclDataType dtype;
    int caseId;
    std::string outputDir;
    // 每个 tensor 根据 test_config.json 的 param_name 填写路径、shape、dtype。
    // 示例：std::string xPath; std::vector<int64_t> xShape; aclDataType xDtype;
};

OpParams ParseArgs(int argc, char** argv) {
    OpParams p;
    for (int i = 1; i < argc; ++i) {
        std::string key = argv[i];
        std::string val = "true";
        if (i + 1 < argc && std::string(argv[i + 1]).rfind("--", 0) != 0) {
            val = argv[++i];
        }
        if (key == "--shape") p.shape = ParseShape(val);
        else if (key == "--dtype") p.dtype = ParseDtype(val);
        else if (key == "--case-id") p.caseId = std::stoi(val);
        else if (key == "--output-dir") p.outputDir = val;
        // Agent 在此添加算子 input/output 参数解析。参数名必须与
        // test_config.json 的 param_name（或未配置时的 name）一致。
        // 示例：
        //   else if (key == "--x") p.xPath = val;
        //   else if (key == "--x-shape") p.xShape = ParseShape(val);
        //   else if (key == "--x-dtype") p.xDtype = ParseDtype(val);
        //   else if (key == "--z-shape") p.zShape = ParseShape(val);
        //   else if (key == "--z-dtype") p.zDtype = ParseDtype(val);
        else {
            ERROR_LOG("unknown argument: %s", key.c_str());
            std::exit(FAILED);
        }
    }
    return p;
}
// ============ Agent 填写区结束 ============

int main(int argc, char** argv) {
    auto params = ParseArgs(argc, argv);

    aclrtStream stream;
    if (InitResource(0, stream) != SUCCESS) return FAILED;

    int64_t totalElements = GetTotalElements(params.shape);
    int64_t elemSize = GetElemSize(params.dtype);
    int64_t dataSize = totalElements * elemSize;

    // ============ Agent 填写区：创建 tensor + 调用 aclnn ============
    // 1. 读取输入 bin 文件
    //    std::vector<char> xData;
    //    if (!ReadBinFileExact(params.xPath, dataSize, xData)) return FAILED;

    // 2. 申请设备内存 + 拷贝输入
    //    void *xDev;
    //    aclrtMalloc(&xDev, dataSize, ACL_MEM_MALLOC_HUGE_FIRST);
    //    aclrtMemcpy(xDev, dataSize, xData.data(), dataSize, ACL_MEMCPY_HOST_TO_DEVICE);

    // 3. 申请输出设备内存
    //    void *zDev;
    //    aclrtMalloc(&zDev, dataSize, ACL_MEM_MALLOC_HUGE_FIRST);

    // 4. 创建 aclTensor
    //    auto* inputX = CreateAclTensor(xDev, params.shape, params.dtype);
    //    auto* outputZ = CreateAclTensor(zDev, params.shape, params.dtype);

    // 5. 两阶段调用
    //    uint64_t wsSize = 0;
    //    aclOpExecutor* executor;
    //    CHECK_ACL(aclnn{{OpName}}GetWorkspaceSize(inputX, ..., outputZ, &wsSize, &executor));
    //    void* ws = nullptr;
    //    if (wsSize > 0) aclrtMalloc(&ws, wsSize, ACL_MEM_MALLOC_HUGE_FIRST);
    //    CHECK_ACL(aclnn{{OpName}}(ws, wsSize, executor, stream));
    //    CHECK_ACL(aclrtSynchronizeStream(stream));

    // 6. 拷回输出 + 写文件
    //    std::vector<char> result(dataSize);
    //    aclrtMemcpy(result.data(), dataSize, zDev, dataSize, ACL_MEMCPY_DEVICE_TO_HOST);
    //    std::string outPath = params.outputDir + "/case" + std::to_string(params.caseId) + "_z_actual.bin";
    //    if (!WriteBinFile(outPath, result.data(), dataSize)) return FAILED;

    // 7. 清理
    //    aclDestroyTensor(inputX); aclDestroyTensor(outputZ);
    //    aclrtFree(xDev); aclrtFree(zDev);
    //    if (ws) aclrtFree(ws);
    // ============ Agent 填写区结束 ============

    DestroyResource(0, stream);
    return SUCCESS;
}
