/**
 * @file common.cpp
 *
 * Common utilities implementation for AclNNInvocation test projects.
 * Generic — copy as-is for any operator.
 */
#include "common.h"

#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>

bool ReadFile(const std::string &filePath, size_t &fileSize,
              void *buffer, size_t bufferSize)
{
    struct stat sBuf;
    if (stat(filePath.c_str(), &sBuf) == -1) {
        ERROR_LOG("failed to stat file %s", filePath.c_str());
        return false;
    }
    if (!S_ISREG(sBuf.st_mode)) {
        ERROR_LOG("%s is not a regular file", filePath.c_str());
        return false;
    }

    std::ifstream file(filePath, std::ios::binary);
    if (!file.is_open()) {
        ERROR_LOG("cannot open file %s", filePath.c_str());
        return false;
    }

    file.seekg(0, std::ios::end);
    size_t size = file.tellg();
    if (size > bufferSize) {
        ERROR_LOG("file size %zu exceeds buffer size %zu", size, bufferSize);
        file.close();
        return false;
    }

    file.seekg(0, std::ios::beg);
    if (size > 0) {
        file.read(static_cast<char *>(buffer), size);
    }
    fileSize = size;
    file.close();
    return true;
}

bool WriteFile(const std::string &filePath, const void *buffer, size_t size)
{
    if (buffer == nullptr && size > 0) {
        ERROR_LOG("write failed: buffer is nullptr");
        return false;
    }

    int fd = open(filePath.c_str(), O_RDWR | O_CREAT | O_TRUNC,
                  S_IRUSR | S_IWUSR);
    if (fd < 0) {
        ERROR_LOG("cannot create file %s", filePath.c_str());
        return false;
    }

    ssize_t written = 0;
    if (size > 0) {
        written = write(fd, buffer, size);
    }
    close(fd);
    if (static_cast<size_t>(written) != size) {
        ERROR_LOG("write incomplete: %zd / %zu bytes", written, size);
        return false;
    }
    return true;
}

std::vector<char> ReadBinFile(const std::string &path)
{
    FILE *fp = fopen(path.c_str(), "rb");
    if (!fp) {
        WARN_LOG("cannot open %s", path.c_str());
        return {};
    }
    fseek(fp, 0, SEEK_END);
    size_t sz = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    std::vector<char> buf(sz);
    if (sz > 0) {
        fread(buf.data(), 1, sz, fp);
    }
    fclose(fp);
    return buf;
}

bool ReadBinFileExact(const std::string &path, size_t expectedSize,
                      std::vector<char> &data)
{
    data.clear();

    struct stat sBuf;
    if (stat(path.c_str(), &sBuf) == -1) {
        ERROR_LOG("input file missing: %s", path.c_str());
        return false;
    }
    if (!S_ISREG(sBuf.st_mode)) {
        ERROR_LOG("input path is not a regular file: %s", path.c_str());
        return false;
    }
    if (sBuf.st_size < 0 || static_cast<size_t>(sBuf.st_size) != expectedSize) {
        ERROR_LOG("input %s bytes mismatch: got %lld, expected %zu",
                  path.c_str(), static_cast<long long>(sBuf.st_size), expectedSize);
        return false;
    }

    FILE *fp = fopen(path.c_str(), "rb");
    if (!fp) {
        ERROR_LOG("cannot open input file %s", path.c_str());
        return false;
    }

    data.resize(expectedSize);
    if (expectedSize > 0) {
        size_t readCount = fread(data.data(), 1, expectedSize, fp);
        if (readCount != expectedSize) {
            ERROR_LOG("read incomplete from %s: %zu / %zu bytes",
                      path.c_str(), readCount, expectedSize);
            fclose(fp);
            return false;
        }
    }
    fclose(fp);
    return true;
}

bool WriteBinFile(const std::string &path, const void *data, size_t size)
{
    if (data == nullptr && size > 0) {
        ERROR_LOG("write failed: buffer is nullptr");
        return false;
    }

    FILE *fp = fopen(path.c_str(), "wb");
    if (!fp) {
        ERROR_LOG("cannot write %s", path.c_str());
        return false;
    }
    if (size > 0) {
        size_t written = fwrite(data, 1, size, fp);
        if (written != size) {
            ERROR_LOG("write incomplete to %s: %zu / %zu bytes",
                      path.c_str(), written, size);
            fclose(fp);
            return false;
        }
    }
    if (fclose(fp) != 0) {
        ERROR_LOG("failed to close output file %s", path.c_str());
        return false;
    }
    INFO_LOG("wrote %zu bytes to %s", size, path.c_str());
    return true;
}

int InitResource(int32_t deviceId, aclrtStream &stream)
{
    CHECK_ACL(aclInit(nullptr));
    CHECK_ACL(aclrtSetDevice(deviceId));
    CHECK_ACL(aclrtCreateStream(&stream));
    INFO_LOG("ACL initialized: device=%d", deviceId);
    return SUCCESS;
}

void DestroyResource(int32_t deviceId, aclrtStream stream)
{
    if (stream != nullptr) {
        aclrtDestroyStream(stream);
    }
    aclrtResetDevice(deviceId);
    aclFinalize();
    INFO_LOG("ACL resources destroyed");
}

aclTensor* CreateAclTensor(void *devMem, const std::vector<int64_t> &shape,
                           aclDataType dtype, aclFormat format)
{
    int64_t ndim = shape.size();
    std::vector<int64_t> strides(ndim);
    int64_t stride = 1;
    for (int64_t i = ndim - 1; i >= 0; --i) {
        strides[i] = stride;
        stride *= shape[i];
    }

    aclTensor *tensor = aclCreateTensor(
        shape.data(), ndim,
        dtype,
        strides.data(), 0,
        format,
        shape.data(), ndim,
        devMem
    );
    return tensor;
}

// ============================================================================
// Dtype 映射（ParseDtype / GetElemSize）
//
// ⚠️ 必须与 scripts/run_tests.py 顶部的 DTYPE_MAP 键集合严格对齐。
//    不对齐的症状极隐蔽：python 侧按 dtype X 生成 bin 文件，C++ 侧 fallback
//    到 dtype Y，aclnn 把同一块字节当 Y 解释，kernel 按 Y 解读 X bytes，
//    结果是"系统性精度偏差"（例如 bf16 被当作 fp16 会产出 ~1.2x 偏差），
//    **不会报错、不会崩溃**，只会让精度验证莫名其妙失败。
//    因此默认分支必须立刻终止程序，禁止静默 fallback。
// ============================================================================

int64_t GetElemSize(aclDataType dtype)
{
    switch (dtype) {
        case ACL_FLOAT16: return 2;
        case ACL_FLOAT:   return 4;
        case ACL_BF16:    return 2;
        case ACL_INT8:    return 1;
        case ACL_INT16:   return 2;
        case ACL_INT32:   return 4;
        case ACL_INT64:   return 8;
        case ACL_UINT8:   return 1;
        case ACL_UINT16:  return 2;
        case ACL_UINT32:  return 4;
        case ACL_UINT64:  return 8;
        case ACL_BOOL:    return 1;
        default:
            ERROR_LOG("GetElemSize: 未知 aclDataType (%d)，中断以避免数据错位", (int)dtype);
            std::abort();
    }
}

int64_t GetTotalElements(const std::vector<int64_t> &shape)
{
    int64_t total = 1;
    for (auto s : shape) total *= s;
    return total;
}

std::vector<int64_t> ParseShape(const std::string &s)
{
    std::vector<int64_t> shape;
    size_t start = 0;
    while (start < s.size()) {
        size_t end = s.find(',', start);
        if (end == std::string::npos) end = s.size();
        shape.push_back(std::stoll(s.substr(start, end - start)));
        start = end + 1;
    }
    return shape;
}

aclDataType ParseDtype(const std::string &s)
{
    if (s == "float16")  return ACL_FLOAT16;
    if (s == "float32")  return ACL_FLOAT;
    if (s == "hifloat32") return ACL_FLOAT;
    if (s == "bfloat16") return ACL_BF16;
    if (s == "int8")     return ACL_INT8;
    if (s == "int16")    return ACL_INT16;
    if (s == "int32")    return ACL_INT32;
    if (s == "int64")    return ACL_INT64;
    if (s == "uint8")    return ACL_UINT8;
    if (s == "uint16")   return ACL_UINT16;
    if (s == "uint32")   return ACL_UINT32;
    if (s == "uint64")   return ACL_UINT64;
    if (s == "bool")     return ACL_BOOL;
    ERROR_LOG("ParseDtype: 未知 dtype '%s'，中断以避免数据错位（请在 run_tests.py DTYPE_MAP 与本函数同步补全）", s.c_str());
    std::abort();
}
