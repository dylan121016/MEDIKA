<h1 align="center">MEDIKA</h1>

<p align="center"><strong>一个属于自己家的 AI 健康助手。</strong><br>
把散落的检查单整理成一家人的健康档案，看懂每次化验的变化，带着更清楚的问题去就诊。<br>
你的记录和医疗模型，都留在自己的 Mac 上，不交给任何公司。</p>

<p align="center">
<a href="#安装">安装</a> ·
<a href="#提问">提问</a> ·
<a href="#用示例家庭体验">体验示例</a> ·
<a href="#导入你的资料">导入资料</a> ·
<a href="#在-iphone-上">iPhone</a> ·
<a href="#在-android-上">Android</a> ·
<a href="docs/security.md">隐私</a> ·
<a href="docs/safety.md">安全</a>
</p>

![MEDIKA 对比示例家庭五次铁蛋白与血红蛋白结果，共用日期轴，并可保存问题](docs/readme/family-comparison.png)

**“我的铁蛋白和血红蛋白这段时间一起怎么变化的？”** 在示例记录里，两项都在 2025 年 7 月 19 日降到历史最低。选中那天，就能核对两份报告上的数值、单位和参考范围。MEDIKA 直接从记录里算出对比，不依赖模型也能离线看图。但数字本身说明不了变化的原因。

> MEDIKA 提供健康信息，也可能出错。请核对原始报告，诊疗决定请与医生讨论。遇到急症请立即拨打 **120** 或当地急救电话。详见[免责声明](DISCLAIMER.md)和[已知问题](docs/known-issues.md)。

## 安装

在 **Apple 芯片、macOS 14 或更新版本** 的 Mac 上，先查看[安装脚本](install.sh)，再在终端里运行：

```sh
curl -fsSL https://raw.githubusercontent.com/dylan121016/MEDIKA/main/install.sh | bash -s -- --no-models
```

在"应用程序"里打开 **MEDIKA**。安装会装上应用、运行环境和公开的参考资料。先不用模型，直接体验资料整理、趋势图和一个离线测试题库。你可以在安装时或之后到"设置"里添加本地医疗模型。全程不需要账号、API Key 或订阅。

- 有可用的 Swift 工具链时，安装脚本会编译一个原生 Mac 应用（支持 iPhone 互传和文件夹选择）；否则会在浏览器里打开同一套本地界面。部分文档功能需要较新的 macOS 或开发者工具。
- 应用在本地签名，未经 Apple 公证。安装脚本使用 `~/Library/Application Support/MEDIKA` 目录，下载过程需要联网，请留出时间和磁盘空间。
- **首次打开**若被 macOS 拦截（"无法验证开发者"），在"应用程序"里**按住 Control 点击** MEDIKA → 打开 → 弹窗里再点"打开"；以后直接双击即可。
- 更新时先备份你的健康库、退出 MEDIKA，再运行一次上面的命令。[卸载脚本](uninstall.sh)可选择保留或删除你的记录（删除应用不会删记录，记录单独放在 `Application Support/MEDIKA`）。

## 提问

打开 **今天**（Today），不导入任何资料也能开始。

- **快速查询**在本机查找健康主题和化验指南。试试"改善睡眠"，打开"怎样才能睡得更好？"，或直接输入"什么是铁蛋白？"。完整来源可离线阅读。这个模式不用模型、不读家庭记录、不保存对话，点"清除"即可从界面移除查询记录。
- **向 MEDIKA 提问**会用你下载的医疗模型展开对话。用你自己的话描述症状、想问药师的问题，或选一项化验结果让它解释。发送前看清问题旁边对应的家庭成员。对话只保存在本地加密库里。
- **带上证据**。问"我的铁蛋白和血红蛋白一起怎么变化的？"，或在"健康"里选中具体读数。选定日期、打开原始化验单，把问题存起来留给下次就诊。

快速查询是按主题名匹配的，可能漏掉某个主题或警示信号，也无法评估你的症状。请阅读[安全说明](docs/safety.md)，了解两种模式的边界。

## 用示例家庭体验

在原生 Mac 欢迎界面选择 **体验示例家庭**；或在[源码检出](#构建与测试)后运行 `make demo`，在终端里打开那条私有本地链接。示例家庭住在一个临时加密库里，和你自己的记录完全分开。请勿把真实姓名、问题或文件带进这个演示。

1. **跟随林静的补铁结果**。在提问里对比两次化验，改动日期，追着一项读数找到它的来源，并为就诊存一个问题。
2. **查看张伟的糖化血红蛋白**。选"阅读报告"，点第二页的葡萄糖那一行，看它的参考范围和更早的读数，再顺着链接回到 A1c。
3. **为王秀兰的就诊做准备**。打开"健康 → 历史"，选中想讨论的结果，预览一份简短报告，并选择是否包含姓名、化验名称、既往读数或就诊问题。

![阅读器在张伟的示例报告第二页高亮 A1c，显示其参考范围、相对 3 月的变化、读数指南和到葡萄糖的链接](docs/readme/family-reader.png)

**逐行读懂报告。** 在页面上选一个已标注的结果，或搜索已保存的结果列表，查看它的[历史](docs/readme/family-open.png)和[原文](docs/readme/family-page.png)。打开读数指南，或为医生修改一个问题。这些步骤不需要模型。[阅读器能显示什么](docs/importing.md#read-a-report)取决于文件和你保留的结果。

## 你的结果，随时间变化

![八个日期的结果，未做检查的日期留有空档](docs/readme/family-history.png)

**追踪一项或对比一组。** 搜索名称和缩写，按标记筛选，选更早的日期，或最多选八项读数。每项读数在有据可查时都保留自己的单位和参考范围，`<5` 这样的上下限会照原样显示。当日期、单位、来源或修订版本让对比不可靠时，MEDIKA 会拒绝对比。单看一个标记，不能说明你是否需要治疗。

**问下一个问题。** 选中结果，问它测的是什么、为什么两家实验室范围不同、下次就诊该问什么。装了模型后，MEDIKA 会用本地医疗资料解释这些读数。展开"MEDIKA 如何回答"核对来源。链接帮你验证答案，但不能保证答案一定正确。

**只带走你选择的部分。** 打印或存成 PDF，带上你的问题；把选中的结果导出为 CSV 或 FHIR R4 集合。[导出格式](docs/importing.md#export-selected-results)字段不同，导出的文件不加密。医院可能需要别的格式。

## 导入你的资料

| 你手上的资料 | 怎么导进来 |
| --- | --- |
| 几个数字 | 手工录入、粘贴表格，或导入[示例 CSV](docs/example-labs.csv)。保存前逐行核对。 |
| 化验单 | 打开 PDF、照片或扫描件，把提取出的数值和日期与原件对照。Mac 应用可在导入窗口打开时检查你选定的本地文件夹。 |
| Apple 健康 | 用导出的 ZIP，或从 [iPhone 应用](companion/README.md)发送选中的读数。 |
| Android | 下载医院门户报告，或从 [Android 源码预览](android/README.md)带来选中的化验。 |
| 医院公众号/患者门户 | 下载支持的 FHIR 或 C-CDA 记录、门户 ZIP 或报告。[各门户说明](docs/importing.md)涵盖 MyChart、VA、Kaiser、Quest、Labcorp 等。 |
| 其他临床文件 | 导入受支持的单患者 [HL7 v2 化验报告](docs/importing.md#hl7-v2-lab-reports)，或查看 DICOM 影像文件。 |

一次只导入一个人，并核对记录属于谁。部分结构化记录可立即保存；照片、含糊的行和待确认的修改可能需要你复核。MEDIKA 可能看漏第二个人、某个日期、某项结果或某处更正。它不与医院门户持续连接，也从不需要你的医院账号密码。

## 在 iPhone 上

| 查一项化验 | 看一条结果 | 带上就诊问题 |
| --- | --- | --- |
| ![离线 iPhone 资料库](docs/readme/iphone-library.png) | ![选中日期的 A1c 历史及参考范围](docs/readme/iphone-result.png) | ![iPhone 上的就诊记录与问题](docs/readme/iphone-visit.png) |

**[iPhone 配套应用](companion/README.md)** 是 iOS 17+ 源码项目。可离线查化验、查看支持的 Apple 健康读数、扫描纸质报告，并通过局域网把选中的内容传给 Mac 原生应用。传输需手动确认：核对编码、逐次批准。就诊副本可带回手机，可选择保留最多七天。

传输是手动的，手机没有后台同步，医疗模型的回答都在 Mac 上运行。真机运行需要 Xcode、Apple 开发者团队和相应权限，仍需设备测试，没有 App Store 或 TestFlight 版本。

## 在 Android 上

| 查一项化验 | 选一个日期 | 看清楚什么会离开手机 |
| --- | --- | --- |
| ![Android 上的血红蛋白指南](docs/readme/android-guide.png) | ![Android 上同一条示例铁蛋白结果](docs/readme/android-low.png) | ![保存加密文件前的 Android 选择复核](docs/readme/android-check.png) |

**[Android 源码预览](android/README.md)** 读取受支持的 FHIR 化验文件，并可在兼容设备上请求对健康连接（Health Connect）中化验结果的只读访问。离线查化验、看既往读数，把选中的内容加密打包传给 Mac。应用不申请联网权限，文件存哪里由你决定。

这些图片来自用虚构记录跑的 Android 框架测试。阅读器面向 Android 8 及以上，健康连接需要更新的系统支持。APK 构建和真机流程尚未验证，没有发布 APK 或 Play 商店版本。

## 一家人的地方

![今天显示家庭成员最近的化验、变化和日常测量](docs/readme/family-today.png)

每个成员都有自己的时间线、文档、药品、过敏史、日常测量和就诊记录。持续维护一份问题清单，打印就诊简报，并把医生说的话记下来。药品说明在本地查，可能的相互作用请咨询药师。**绝不要仅凭 MEDIKA 的回答开始、停用或更改任何药物。**

## 隐私与安全

- **本机处理**。没有托管模型，没有分析服务。联网只发生在安装、下载、你点开的链接和你发起的传输。本机记录服务只监听回环地址；手机传输时会临时开一条独立的加密本地连接。
- **加密存储**。标准安装使用 SQLCipher、加密文件和钥匙串密钥。请保护好你的 Mac 账户、开启 FileVault，并对健康库做加密备份。原始下载、导出、打印件和部分临时文件需要另行保护。
- **共用一台 Mac**。可选的成员密码和空闲锁定会在应用内隐藏记录。所有成员共用一个库和一把密钥；密码挡不住能控制你 macOS 账户的人。详见[安全模型](docs/security.md)。
- **能力边界**。MEDIKA 会检查急症措辞、核对关于你读数的部分说法，并可能拦下不安全的内容。它仍可能漏掉急症，或给出看似合理的错误答案。请读[安全说明](docs/safety.md)、[测试结果与失败项](docs/brain-eval.md)和[参考来源](docs/sources.md)。测试用的是虚构案例，不代表临床准确性。

## 你的 Mac 上跑什么

**自动**会按内存选一个 Google MedGemma 2 模型，**精简**用 E4B。下面是主模型、视觉组件和小型辅助模型的大致下载量；应用本身、公开资料和其他可选模型另外占空间。

| 统一内存 | 自动选择 | 大致下载量 |
| --- | --- | ---: |
| 低于 24 GB | E4B Q4_K_M | 7 GB |
| 24–47 GB | 26B Q4_K_M | 18 GB |
| 48–95 GB | 26B Q8_0 | 28 GB |
| 96 GB 及以上 | 26B BF16 | 52 GB |

想连模型一起装，去掉上面命令里的 `-s -- --no-models`；想要精简版，把 `--no-models` 换成 `--small`。[测量数据](docs/brain-eval.md)来自一台 64 GB 的 Mac，可用内存、其他应用和模型选择都会影响速度。

MEDIKA 用 [llama.cpp](https://github.com/ggml-org/llama.cpp) 运行公开的医疗模型，在代码里取记录、算对比、核对部分答案，**不会用你家人的数据重新训练模型**。详见[模型目录](server/haven/config.py)、[Google 模型卡](https://developers.google.com/health-ai-developer-foundations/medgemma/model-card)、[OpenMed 与可选辅助模型](docs/specialists.md)和[依赖许可](docs/dependencies.md)。下载的模型另有发布方条款，包括 MedGemma 的 Google Health AI Developer Foundations 条款。

公开参考资料包括通过 openFDA 获取的 FDA 说明书和 MedlinePlus 的健康主题。本产品使用美国国家医学图书馆（NLM）的公开数据；NLM 对本产品不负责，也不背书。

## 我为什么做这个

我有临床医学背景，家里人偶尔会拿着检查单来跟我讨论病情。可我的专业覆盖不了所有问题；把病历上传到在线大模型，又担心隐私泄露，而且它也帮不上整理的忙。于是就有了做这么一个东西的念头——一个放在自己家里的 AI 健康助手，帮一家人把健康管理这件事做得更清楚一点。

我把它免费开源出来，因为几乎每个家庭都有同样的难题，也因为装着一家人健康记录的软件，本来就应该是你能亲自检查的。

## 构建与测试

Mac 上装有 [uv](https://docs.astral.sh/uv/)、Node 和 pnpm 后，在一份新检出的源码里运行下面的命令。示例命令会打印一条私有本地链接，别把它截进图里；在终端按 Control-C 结束会话。

```sh
git clone https://github.com/dylan121016/MEDIKA.git
cd MEDIKA
make setup
make demo
```

用 `make demo-installed` 配合已下载的模型体验示例；用 `make test`、`make test-review` 和 `make test-companion` 跑服务端、浏览器和传输检查。有 JDK 21 时，`make test-android` 还会跑阅读器和加密文件交换。前置条件和更多命令见[架构与构建指南](docs/architecture.md)。

截图使用的是虚构家庭记录，部分示例扫描件是他人的公有领域图片，[来源与署名见此](server/haven/db/demo_assets/README.md)。

## 反馈与贡献

如果某个界面看不懂、某个文件读错了，请[提一个 issue](https://github.com/dylan121016/MEDIKA/issues)，并附上虚构的示例。**切勿发布个人健康记录、令牌、真实记录截图或未脱敏的日志。** 安全问题请通过 [SECURITY.md](SECURITY.md) 私下报告。欢迎提交 Pull Request。

MEDIKA 采用 [MIT 许可](LICENSE)开源，Copyright © 2026 dylan121016。
