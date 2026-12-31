# MEDIKA Android 配套应用（源码预览）

查询检测项目、跟进读数变化，并选择带回 Mac 的内容。检测库和示例无需权限提示即可使用。医疗模型的回答仍在 Mac 上运行。

**源码预览。** 阅读器、界面和与 Mac 的交换已通过 JVM 测试，使用 Android 框架代码和虚构记录。Android 项目已生成资源；APK 组装、真实健康连接权限界面、机构行为、硬件及 Play 发布仍未验证。目前没有已发布的 APK。

| 从示例开始 | 查看更早日期 | 核对所选内容 |
| --- | --- | --- |
| ![Android 示例首页](../docs/readme/android-home.png) | ![选择 2025 年 7 月 19 日显示来源标注的偏低值与对比](../docs/readme/android-low.png) | ![生成加密文件前核对字段](../docs/readme/android-check.png) |

这些图片来自[界面测试](app/src/test/java/org/medika/phone/ReaderTest.java)中的 Android 原生框架渲染，记录均为虚构。中文界面由显示层本地化处理，检测编码和文件内容保持原始格式。

## 体验步骤

1. 点示例铁蛋白图表。向前回退两个日期，查看被标注为偏低的结果；说明文字会把所选日期与前一次比较。也可以直接点图表上的点，或阅读带日期的列表。
2. 打开 **查询检测**，搜索 `718-7`、`Hgb` 或 `hemoglobin`。[共享词库](../companion/MEDIKA/LabGlossary.json)包含 107 条定义、用于 63 个条目的 22 篇简短指南、参考资料和就诊问题。中文界面会显示中文名称与说明，但编码搜索仍使用原始标识。
3. 选择 **打开化验文件**，通过 Android 系统文件选择器打开受支持的 FHIR R4 JSON。可以使用 Mac 的[所选结果 FHIR 导出](../docs/importing.md#export-selected-results)。该 JSON 不加密，请保护好原文件和副本。
4. 在受支持的设备上选择 **选择健康连接数据**。权限仅用于读取化验结果。选择一个来源后即可授权；可随时在健康连接中撤销。

阅读器和文件读取面向 Android 8 及以上；健康连接化验结果需要[医疗记录支持](https://developer.android.com/health-and-fitness/health-connect/medical-records/read-data)。MEDIKA 会检查 Android 16，或 Android 14 的 SDK 扩展 16 及更高版本，以及化验权限。机构支持情况和系统更新各异。标准的[健康连接备份](https://support.google.com/android/answer/15323271)不包含医疗记录。空结果不代表从未做过某项检测。

## 阅读器检查内容

- [LabImport](app/src/main/java/org/medika/phone/LabImport.java) 接受受支持的实验室 Observation，或带明确患者引用的 Bundle（collection、document、searchset）。每个文件只对应一位患者。读取器会检查 REST 条目中相对患者引用与来源及服务路径的关系，拒绝不一致或缺失引用、重复 ID、重复对象键、分页链接和过度嵌套。它不验证完整的 FHIR 实现指南，也不核实文件提供者身份。
- [Observation](app/src/main/java/org/medika/phone/Observation.java) 处理受支持的数量、上下限、文本、编码值和组件。它保留本地采集日期，忽略报告发布日期。请到原始记录中核对被省略、已修订、已更正和状态未知的结果。未支持的解释代码和参考范围可能不显示。空白标注不代表结果正常。
- 图表需要同一 LOINC 编码、相同单位、确定数值和不同日期。点与点之间的连线只是视觉辅助；不同实验室的方法可能不同。请核对原报告中的参考范围，并[与医生讨论结果](https://medlineplus.gov/lab-tests/how-to-understand-your-lab-results/)。
- 文件上限为 4 MiB。一次会话最多接受 1,000 个资源，并对页面、组件、文本和结果总数设限。某些记录和媒体不在读取范围内。文件被拒绝时可尝试更小的报告。
- 如遇可能的急症，请立即拨打当地急救电话，不要等待应用检查报告。

## 把所选结果带回 Mac

在手机上点 **选择结果发送到 Mac**，最多选择 100 条读数。默认没有预选项。保存前请核对字段，然后选择 **保存加密 ZIP**。请选择可信文件夹。保存或取消都会清除核对页面。

请把显示的编码与文件分开保存。编码包含三段短横线，离开 MEDIKA 前请记下或妥善保存。应用没有找回服务。任何拿到文件和编码的人都能读取它。

在 Mac 上，于 **添加记录** 中选择正确成员，添加 `MEDIKA.zip` 并输入编码。接受前请核对日期、数值、单位、标注和状态。编码错误会留下无法打开的文件。未选中的行不会写入。示例不能导出。

## 隐私边界

- [清单](app/src/main/AndroidManifest.xml)只请求一项读取权限。Android 版 MEDIKA 不申请网络、相机或广泛存储权限，不执行后台同步，也不发送分析数据。[系统文件选择器](https://developer.android.com/training/data-storage/shared/documents-files)仍可能使用会把文件同步到其他位置的服务。输入法、辅助设备和设备软件各有自己的隐私边界。
- 应用只在内存中保留一次核对，关闭报告、切到后台或闲置五分钟后清除。保存期间，只有加密文件和编码需要等待文件选择器。进程被杀或重启可能使保存失效。应用设置 `FLAG_SECURE`、禁用备份，且不把报告内容写入实例状态。清除视图不能保证擦除每个内存副本，也不能保护已被攻陷的手机。
- [Transfer](app/src/main/java/org/medika/phone/Transfer.java) 使用 [Zip4j](https://github.com/srikanth-lingala/zip4j) 在内存中创建 AES-256 AE-2 ZIP。每个文件使用由 32 个字符生成的 20 位随机编码。ZIP 条目名、大小和其他归档元数据可见。加密 CSV 包含检测名称、结果、单位、日期、参考范围、标注、LOINC 和状态，不含机构、患者、账号、备注或 ID 列。检测文字和日期仍可能识别出个人。同时拿到文件和编码的人都能读取。
- Mac 导入时会解密临时副本。长期库存储与暂存文件的区别见 [Mac 安全说明](../docs/security.md)。

## 构建或测试

请使用完整检出目录，以便获得共享词库、字体授权和应用图标。在装有 JDK 21 的 macOS 或 Linux 上，从仓库根目录运行基于 Android 框架代码的阅读器检查：

```sh
cd android
./gradlew -p checks test -Pframes
```

[独立检查模块](checks/build.gradle)使用 Android 框架产物、Robolectric 和 JVM 原生图形。首次运行需要联网下载固定版本的 Gradle、依赖库和测试框架。截图渲染到 `checks/build/screens`，这条路径不需要 Android SDK。中文 README 截图由 `CNScreenshots` 生成。

若需要完整的往返测试，请配置 [Mac 服务端](../docs/architecture.md#working-on-it)，然后在仓库根目录运行 `make test-android`。[交换检查](exchange.py)会在临时加密库中生成三行 FHIR 报告，由 Android 选择两条并加密，再由另一个 Mac 库拒绝错误编码、解密文件、核对导入上限和日期。只使用合成文件和编码。

要构建手机应用，请在 Android Studio 中打开 `android` 目录，或使用 JDK 21 及安装了 `android-36-ext18` 平台的 Android SDK：

```sh
./gradlew :app:assembleDebug :app:testDebugUnitTest
```

用真实记录前，请在真机上测试发布签名、无障碍、权限拒绝与撤销、系统文件提供者、后台中断及健康连接，并使用指定测试数据。分发前请确认最终合并清单，并遵循 [Google 当前的健康连接要求](https://developer.android.com/health-and-fitness/health-connect/get-started)。
