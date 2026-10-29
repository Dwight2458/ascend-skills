<h1 align="center">MindStudio Training Tools</h1>

<div align="center">
<h2>Ascend AI Training Development Toolchain</h2>

 [![Ascend](https://img.shields.io/badge/Community-MindStudio-blue.svg)](https://www.hiascend.com/en/developer/software/mindstudio) 
 [![License](https://badgen.net/badge/License/MulanPSL-2.0/blue)](./LICENSE)

</div>

## ✨ What's New

<span style="font-size:14px;">

🔹 **[2026.03.28]**: The Accuracy Debugging module (debug directory) has been officially sunset. For details, see the [Announcement](https://gitcode.com/Ascend/mstt/discussions/2)  
🔹 **[2026.02.25]**: The Tinker parallel strategy automatic tuning system is officially open-sourced. For details, see the [Tinker Project](https://gitcode.com/Ascend/tinker).  
🔹 **[2026.01.12]**: The license for this repository has been updated. For details, see the [Announcement](https://gitcode.com/Ascend/mstt/discussions/1).  
🔹 **[2025.12.31]**: The MindStudio training development toolchain is fully open source.

</span>

## ℹ️ Introduction

MindStudio Training Tools (msTT) is a training development toolchain focused on solving key challenges in model training. It provides three core tools for analysis & migration, accuracy debugging, and performance tuning, to efficiently address issues such as migration failures, loss anomalies, and performance bottlenecks, delivering a minimalist development experience with optimized accuracy and performance.

<img src="./docs/en/figures/readme/fullview.svg" width="1200"/>

## ⚙️ Features

msTT provides the following series of tools:

| Category | Tool                                                                                      | Function                                                |
|:--:|:------------------------------------------------------------------------------------------|:---------------------------------------------------|
| Migration | [**msTransplant**](./msfmktransplt/docs/en/msfmktransplt_instruct.md)                                                      | **【Analysis and migration】** One-click migration of PyTorch training scripts to the Ascend NPU, supporting migration with minimal or zero code changes. |
| Accuracy | [**msProbe**](https://gitcode.com/Ascend/msprobe)                                         | **【Accuracy debugging】** Ascend full-scenario accuracy tool for training accuracy debugging and issue locating.                |
| Accuracy | [**TensorBoard**](https://gitcode.com/Ascend/msprobe/tree/master/plugins/tb_graph_ascend) | **【Hierarchical visualization】** Hierarchically visualizes model structure and accuracy, supporting debugging and comparison with benchmark models to locate accuracy issues.         |
| Performance | [**msProf**](https://gitcode.com/Ascend/msprof)                                           | **【Model tuning】** Full-scenario performance tuning base, profiling CANN and NPU data to improve device tuning efficiency.    |
| Performance | [**msprof-analyze**](https://gitcode.com/Ascend/msprof-analyze)                           | **【Performance analysis】** Performs performance analysis based on collected data to quickly identify performance bottlenecks.                   |
| Performance | [**msMemScope**](https://gitcode.com/Ascend/msmemscope)                                   | **【Memory tuning】** Dedicated memory tuning tool for multi-dimensional memory collection at the entire network level, supporting automatic diagnosis and optimization analysis.        |
| Performance | [**msInsight**](https://gitcode.com/Ascend/msinsight)                                     | **【Visualized tuning】** Visualized performance analysis covering system, operator, and service-oriented scenarios, assisting in performance diagnosis.        |
| Performance | [**Tinker**](https://gitcode.com/Ascend/mstt/tree/master/profiler/tinker)                 | **【Parallelism optimization】** Automatic parallelism strategy optimization for foundation modele. It evaluates single-node NPU based on training scripts and recommends high-performance parallel solutions. |
| Performance | [**bind_core**](https://gitcode.com/Ascend/mstt/tree/master/profiler/affinity_cpu_bind)   | **【One-click core binding】** CPU core binding tool that binds cores according to CPU affinity policies without intrusive project modifications.       |
| Performance | [**msPTI**](https://gitcode.com/Ascend/mspti)                                             | **【Performance profiling】** Ascend-oriented profiling API, enabling the development of NPU application performance analysis tools. |
| Monitoring | [**msMonitor**](https://gitcode.com/Ascend/msmonitor)                                     | **【Online monitoring】** One-stop monitoring, supporting drive persistence and online sampling, for cluster monitoring and issue locating.           |

## 🚀 Quick Start

For PyTorch and MindSpore scenarios, executable samples are provided to connect migration analysis, accuracy debugging, and performance tuning, helping you quickly get started with end-to-end training optimization.

| Training Framework | Quick Start Guide |
|-----------|----------------|
| PyTorch   | [msTT Quick Start in PyTorch Scenarios](docs/en/quick_start/pytorch_mstt_quick_start.md) |
| MindSpore | [msTT Quick Start in MindSpore Scenarios](docs/en/quick_start/mindspore_mstt_quick_start.md) |

## 📘 User Guide

For detailed usage instructions of each tool, refer to the README file in its source code repository, or directly jump via the links in the function introduction table above.

## 🛠️ Contribution Guide

Contributions to the project are welcome. For details, see [Contribution Guide](./docs/en/contributing/contributing_guide.md).

## ⚖️ Related Notes

🔹 [Release Notes](./docs/en/release_notes/release_notes.md)  
🔹 [License Notice](./docs/en/legal/license_notice.md)  
🔹 [Security Statement](./docs/en/legal/security_statement.md)  
🔹 [Disclaimer](./docs/en/legal/disclaimer.md)  

## 🤝 Suggestions and Communication

Everyone is welcome to contribute to the community. If you have any questions or suggestions, please submit an [Issue](https://gitcode.com/Ascend/mstt/issues), and we will respond as soon as possible. Thank you for your support.

|                                      📱 Follow the MindStudio Official Account                                       | 💬 More Communication and Support                                                                                                                                                                                                                                                                                                                                                                                                                                  |
|:-----------------------------------------------------------------------------------------------:|:--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| <img src="./docs/zh/figures/readme/officialAccount.png" width="120"><br><sub>*Scan the code to follow for the latest updates*</sub> | 💡 **Join the WeChat Group**:<br>Follow the official account and reply "communication group" to get the QR code for joining the group.<br><br>🛠️ **Other Channels**:<br>👉 Ascend Assistant: [![WeChat](https://img.shields.io/badge/WeChat-07C160?style=flat-square&logo=wechat&logoColor=white)](https://gitcode.com/Ascend/mstt/blob/master/docs/zh/figures/readme/xiaozhushou.png)<br>👉 Ascend Forum: [![Website](https://img.shields.io/badge/Website-%231e37ff?style=flat-square&logo=RSS&logoColor=white)](https://www.hiascend.com/forum/) |

## 🙏 Acknowledgments

msTT is jointly contributed by the following departments of Huawei:  
🔹 Ascend Computing MindStudio Development Dept  
🔹 Ascend Computing Ecosystem Enablement Dept  
🔹 Ascend AI Cloud Service  
🔹 2012 Distributed Parallel Computing Lab  
🔹 2012 Network Technology Lab  
Thanks for every PR from the community, and contributions to msTT are welcome.
