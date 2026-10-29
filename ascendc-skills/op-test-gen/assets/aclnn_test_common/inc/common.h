/**
 * @file common.h
 *
 * Common utilities for AclNNInvocation test projects.
 * Generic — copy as-is for any operator.
 */
#ifndef COMMON_H
#define COMMON_H

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include <iostream>
#include <fstream>

#include "acl/acl.h"
#include "aclnn/acl_meta.h"

#define SUCCESS 0
#define FAILED 1

#define INFO_LOG(fmt, args...) fprintf(stdout, "[INFO]  " fmt "\n", ##args)
#define WARN_LOG(fmt, args...) fprintf(stdout, "[WARN]  " fmt "\n", ##args)
#define ERROR_LOG(fmt, args...) fprintf(stderr, "[ERROR] " fmt "\n", ##args)

#define CHECK_ACL(expr)                                                     \
    do {                                                                    \
        auto _ret = (expr);                                                 \
        if (_ret != 0) {                                                    \
            ERROR_LOG("%s failed with code %d at %s:%d",                    \
                      #expr, (int)_ret, __FILE__, __LINE__);                \
            return FAILED;                                                  \
        }                                                                   \
    } while (0)

/**
 * @brief Read binary data from file into buffer
 * @param filePath file path
 * @param fileSize actual bytes read (output)
 * @param buffer destination buffer
 * @param bufferSize buffer capacity
 * @return true on success
 */
bool ReadFile(const std::string &filePath, size_t &fileSize,
              void *buffer, size_t bufferSize);

/**
 * @brief Write binary data to file
 * @param filePath file path
 * @param buffer data to write
 * @param size number of bytes
 * @return true on success
 */
bool WriteFile(const std::string &filePath, const void *buffer, size_t size);

/**
 * @brief Read entire file into a vector
 * @param path file path
 * @return file contents as byte vector (empty on failure)
 */
std::vector<char> ReadBinFile(const std::string &path);

/**
 * @brief Read exactly expectedSize bytes from file
 * @param path file path
 * @param expectedSize expected byte count; zero is valid for empty tensors
 * @param data output buffer
 * @return true only when file exists, is regular, and byte count matches
 */
bool ReadBinFileExact(const std::string &path, size_t expectedSize,
                      std::vector<char> &data);

/**
 * @brief Write buffer to file (convenience wrapper)
 * @param path file path
 * @param data pointer to data
 * @param size number of bytes
 * @return true on success
 */
bool WriteBinFile(const std::string &path, const void *data, size_t size);

/**
 * @brief Initialize ACL resources: aclInit, set device, create stream
 * @param deviceId device ID (default 0)
 * @param stream output stream pointer
 * @return SUCCESS or FAILED
 */
int InitResource(int32_t deviceId, aclrtStream &stream);

/**
 * @brief Destroy ACL resources: destroy stream, reset device, finalize
 * @param deviceId device ID
 * @param stream stream to destroy
 */
void DestroyResource(int32_t deviceId, aclrtStream stream);

/**
 * @brief Create an aclTensor from device memory with given shape and dtype
 */
aclTensor* CreateAclTensor(void *devMem, const std::vector<int64_t> &shape,
                           aclDataType dtype,
                           aclFormat format = ACL_FORMAT_ND);

/**
 * @brief Get element size in bytes for an aclDataType
 */
int64_t GetElemSize(aclDataType dtype);

/**
 * @brief 解析逗号分隔的 shape 字符串，如 "8,2048" → {8, 2048}
 */
std::vector<int64_t> ParseShape(const std::string &s);

/**
 * @brief 解析 dtype 字符串，如 "float16" → ACL_FLOAT16
 */
aclDataType ParseDtype(const std::string &s);

/**
 * @brief Compute total number of elements from shape
 */
int64_t GetTotalElements(const std::vector<int64_t> &shape);

#endif // COMMON_H
