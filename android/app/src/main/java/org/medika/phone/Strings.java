package com.medika.phone;

import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Display-only localization for the offline Android preview.
 *
 * The JVM screen checks compile these sources without Android resource
 * processing, so UI text is localized here instead of through generated R
 * resources. Matching, file formats and protocol values always stay in their
 * original machine-readable form.
 */
final class Strings {
    private static final Pattern DIFFERENCE = Pattern.compile(
            "([-\\d.]+ [A-Za-z/]+) (higher|lower) than ([A-Z][a-z]{2} \\d{1,2}, \\d{4})");
    private static final Pattern DATE = Pattern.compile(
            "([A-Z][a-z]{2}) (\\d{1,2}), (\\d{4})");
    private static final Pattern REVIEW_COUNT = Pattern.compile(
            "Review (\\d+) result(s?)");
    private static final Pattern SELECTED_REVIEW = Pattern.compile(
            "(\\d+) selected · Review");
    private static final Map<String, String> ZH = Map.ofEntries(
            Map.entry("Library", "化验库"),
            Map.entry("Look up a test", "查询检测"),
            Map.entry("Search the test library", "搜索检测库"),
            Map.entry("Try ferritin, A1c or 718-7", "试试铁蛋白、A1c 或 718-7"),
            Map.entry("Search by name, abbreviation or LOINC code.", "可按名称、缩写或 LOINC 编码搜索。"),
            Map.entry("Show more tests", "显示更多检测"),
            Map.entry("1 TEST", "1 项检测"),
            Map.entry("TESTS", "项检测"),
            Map.entry("READING GUIDE", "读数指南"),
            Map.entry("ASK AT YOUR VISIT", "就诊时要问的问题"),
            Map.entry("Reference checked ", "参考资料核对日期："),
            Map.entry("Use the range printed on your own report. Talk to your clinician before making a medical decision.", "请使用你自己报告上的参考范围。做诊疗决定前请咨询医生。"),
            Map.entry("Try the shorter name on the report, or check the spelling. Only tests in this offline library appear.", "试试报告上更简短的名称，或检查拼写。这里只显示离线库中的检测。"),
            Map.entry("How does this test fit with my symptoms and other results?", "这项检测如何与我的症状和其他结果联系起来？"),
            Map.entry("Hemoglobin", "血红蛋白"),
            Map.entry("Ferritin", "铁蛋白"),
            Map.entry("Glucose", "葡萄糖"),
            Map.entry("C-reactive protein", "C 反应蛋白"),
            Map.entry("The protein in red blood cells that carries oxygen. Low levels are called anemia.", "红细胞中携带氧气的蛋白质。偏低时称为贫血。"),
            Map.entry("The protein that carries oxygen", "携带氧气的蛋白质"),
            Map.entry("Hemoglobin is the protein in red blood cells that carries oxygen. This test measures how much of that protein is in your blood. A red blood cell count measures the number of cells.", "血红蛋白是红细胞中携带氧气的蛋白质。这项检查测的是血液中这种蛋白的含量；红细胞计数测的是细胞数量。"),
            Map.entry("A low hemoglobin reading can have several causes. Other parts of a blood count, your symptoms and sometimes iron tests help a clinician decide what to look into.", "血红蛋白偏低可能有多种原因。血常规的其他部分、你的症状，有时还有铁相关检查，能帮助医生判断该进一步查什么。"),
            Map.entry("Which other parts of my blood count help explain my hemoglobin result?", "血常规中还有哪些项目有助于解释我的血红蛋白结果？"),
            Map.entry("The body's stored iron.", "反映体内储存的铁。"),
            Map.entry("A measure of your iron stores.", "反映体内储存的铁。"),
            Map.entry("SAMPLE RESULT", "示例结果"),
            Map.entry("◆  The diamond marks a low result.", "◆  菱形表示偏低结果。"),
            Map.entry("Understanding iron stores", "看懂铁储备"),
            Map.entry("Low ferritin can point to low iron stores. Ferritin can also rise during inflammation, so a high value has several possible explanations.", "铁蛋白偏低可能提示铁储备不足；炎症时铁蛋白也会升高，因此偏高有多种可能。"),
            Map.entry("Ferritin is a protein that stores iron. A recent infection or surgery can complicate the picture. Other blood tests, symptoms and recent events can help your clinician interpret this result.", "铁蛋白是储存铁的蛋白质。近期感染或手术会让结果更难判断。其他血液检查、症状和近期情况有助于医生解读。"),
            Map.entry("How do my blood count and other iron tests change what this ferritin result means?", "血常规和其他铁相关检查会如何改变这项铁蛋白结果的含义？"),
            Map.entry("Understand your\nlab results.", "看懂你的\n化验结果。"),
            Map.entry("Look up a test or see what changed between reports. All on this phone.", "查询检测，或看看两次报告之间的变化。全部在本机完成。"),
            Map.entry("Explore a sample", "体验示例"),
            Map.entry("Explore a sample. Ferritin", "体验示例：铁蛋白"),
            Map.entry("Explore a sample. Ferritin, 38 nanograms per milliliter. One earlier value was low.", "体验示例：铁蛋白，38 纳克/毫升。此前有一次结果偏低。"),
            Map.entry("107 definitions available offline", "107 项检测可离线查询"),
            Map.entry("Sample results", "示例结果"),
            Map.entry("SAMPLE", "示例"),
            Map.entry("Sample report", "示例报告"),
            Map.entry("Fictional results. Explore the tests and how they changed.", "虚构结果。可自由查看各项检测及其变化。"),
            Map.entry("Earlier result", "更早的结果"),
            Map.entry("Later result", "更新的结果"),
            Map.entry("Close sample", "关闭示例"),
            Map.entry("Show every test", "显示所有检测"),
            Map.entry("Tests with flags only", "仅看被标注的检测"),
            Map.entry("No supported flags shown. This doesn’t establish that all results are in range.", "没有显示受支持的标注。这不代表所有结果都在范围内。"),
            Map.entry("REPORTED RESULTS", "已报告结果"),
            Map.entry("Report range ", "报告范围 "),
            Map.entry("  ·  Report range ", "  ·  报告范围 "),
            Map.entry("Low · ", "偏低 · "),
            Map.entry("High · ", "偏高 · "),
            Map.entry("Final", "最终结果"),
            Map.entry("Low", "偏低"),
            Map.entry("High", "偏高"),
            Map.entry("Flagged by the source", "来源已标注"),
            Map.entry("◆  Flagged by the source", "◆  来源已标注"),
            Map.entry("Different labs can use different methods. These numbers alone can’t tell you why a result changed.", "不同实验室可能采用不同方法。仅凭这些数字无法解释结果变化的原因。"),
            Map.entry("No flag available", "无可用标注"),
            Map.entry("Range not available", "无可用参考范围"),
            Map.entry("No connecting line. A trend needs distinct dates, final numbers, the same test code and the same units.", "不绘制连线。趋势需要不同日期、确定数值、相同检测编码和相同单位。"),
            Map.entry("Date missing", "日期未知"),
            Map.entry("Earliest result in this report", "本报告中更早的结果"),
            Map.entry("Unchanged", "无变化"),
            Map.entry("Choose results for Mac", "选择结果发送到 Mac"),
            Map.entry("Choose results", "选择结果"),
            Map.entry("Select up to 100 readings for one person. Only checked results will go into the ZIP.", "最多为一位成员选择 100 条读数。只有勾选的结果会写入 ZIP。"),
            Map.entry("Selection", "选择"),
            Map.entry("Check your copy", "核对你的副本"),
            Map.entry("These are the only fields MEDIKA will include. Check that text and test names don’t identify you.", "MEDIKA 只会包含这些字段。请核对文字和检测名称不会暴露你的身份。"),
            Map.entry("Choose a trusted folder. A cloud provider may sync the encrypted ZIP. Keep the code separate.", "请选择可信的文件夹。云服务商可能同步加密 ZIP。请把编码分开保存。"),
            Map.entry("Saving or cancelling clears the review. Your code appears after a successful save.", "保存或取消都会清除本次核对。编码会在保存成功后显示。"),
            Map.entry("Save encrypted ZIP", "保存加密 ZIP"),
            Map.entry("Close", "关闭"),
            Map.entry("Done and clear code", "完成并清除编码"),
            Map.entry("Choose a result to continue", "请选择一项结果后继续"),
            Map.entry("Review selection", "核对所选内容"),
            Map.entry("Encrypted file saved", "加密文件已保存"),
            Map.entry("Review closed after five minutes of inactivity.", "闲置五分钟后，核对页面已关闭。"),
            Map.entry("YOUR FILE CODE", "你的文件编码"),
            Map.entry("Write down this code before leaving. Closing MEDIKA or five minutes of inactivity clears the code.", "离开前请记下此编码。关闭 MEDIKA 或闲置五分钟后编码会清除。"),
            Map.entry("Include all three dashes.", "请包含全部三段短横线。"),
            Map.entry("Open a lab file", "打开化验文件"),
            Map.entry("Choose Health Connect data", "选择健康连接数据"),
            Map.entry("Continue to Health Connect", "继续前往健康连接"),
            Map.entry("Lab access", "化验数据权限"),
            Map.entry("Read access only", "仅读取权限"),
            Map.entry("Read your labs", "读取你的化验结果"),
            Map.entry("Your lab results", "你的化验结果"),
            Map.entry("Privacy", "隐私"),
            Map.entry("How privacy works", "隐私如何运作"),
            Map.entry("On your Mac", "在 Mac 上"),
            Map.entry("Check dates or status for ", "请核对日期或状态："),
            Map.entry("This may be a partial view. Check the latest original report.", "这可能只是部分视图。请核对最新的原始报告。"),
            Map.entry("Status unknown · Check the final report", "状态未知 · 请核对最终报告"),
            Map.entry("The report marks ", "报告标注："),
            Map.entry(" as critical. Follow the lab’s instructions and contact a clinician now. For a possible emergency, call local emergency services now.", "为危急值。请遵循实验室指示并立即联系医生。如遇急症，请立即拨打当地急救电话。"),
            Map.entry(" in this view", "（在当前视图中）"),
            Map.entry(" · Check for an earlier version", " · 请核对更早的版本"),
            Map.entry(" · Check that every result belongs to the same person.", " · 请确认每项结果都属于同一人。"),
            Map.entry("There isn’t an exact match in the offline library. Ask your clinician what this test measures and how to read it.", "离线库中没有完全匹配的项。请询问医生这项检测测什么、该如何解读。"),
            Map.entry("Some flags, reference ranges and tests may be missing. Confirm decisions with your clinician.", "部分标注、参考范围和检测可能缺失。请与医生确认相关决定。"),
            Map.entry("FHIR JSON from a portal or MEDIKA", "来自患者门户或 MEDIKA 的 FHIR JSON"),
            Map.entry("Choose a document in the system file picker.", "请在系统文件选择器中选择文件。"),
            Map.entry("Checking available sources…", "正在检查可用来源…"),
            Map.entry("Checking your file…", "正在检查你的文件…"),
            Map.entry("Reading lab results…", "正在读取化验结果…"),
            Map.entry("Protecting your selection…", "正在保护所选内容…"),
            Map.entry("Saving the encrypted copy…", "正在保存加密副本…"),
            Map.entry("Can’t save this selection", "无法保存所选内容"),
            Map.entry("No file picker is available. Nothing was saved.", "没有可用的文件选择器。未保存任何内容。"),
            Map.entry("There’s no file picker available on this device.", "此设备上没有可用的文件选择器。"),
            Map.entry("The review expired. Remove any empty file and start again.", "核对已过期。请删除可能生成的空文件后重试。"),
            Map.entry("Save cancelled. The review was cleared.", "已取消保存。核对内容已清除。"),
            Map.entry("Save failed. Delete any partial file and try again.", "保存失败。请删除可能生成的部分文件后重试。"),
            Map.entry("Add MEDIKA.zip to the correct person’s records. Type the code and check each result before accepting it.", "把 MEDIKA.zip 添加到对应成员的记录中。输入编码并在接受前逐项核对结果。"),
            Map.entry("Keep the code separate from the ZIP. This is the only time MEDIKA will show it.", "请把编码与 ZIP 分开保存。这是 MEDIKA 唯一一次显示编码。"),
            Map.entry("MEDIKA couldn’t open this file. Choose a readable FHIR JSON file.", "MEDIKA 无法打开此文件。请选择可读取的 FHIR JSON 文件。"),
            Map.entry("MEDIKA couldn’t protect this file. No results were saved.", "MEDIKA 无法保护此文件。未保存任何结果。"),
            Map.entry("LabGlossary.json", "LabGlossary.json"),
            Map.entry("Library unavailable", "检测库不可用"),
            Map.entry("Install a complete copy of MEDIKA to open the offline test library.", "请安装完整的 MEDIKA 以打开离线检测库。"),
            Map.entry("This stays on your phone.", "这些内容只留在你的手机上。"),
            Map.entry("Health Connect labs need Android 14 with the medical records update or later. You can still use a FHIR file.", "健康连接化验结果需要 Android 14 及医疗记录更新或更高版本。你仍可使用 FHIR 文件。"),
            Map.entry("MEDIKA asks Health Connect for lab results. Other health categories stay private.", "MEDIKA 只向健康连接请求化验结果。其他健康类别保持私密。"),
            Map.entry("MEDIKA keeps results from different sources separate. Choose the provider and app you recognize.", "MEDIKA 会将不同来源的结果分开保存。请选择你认识的机构和来源应用。"),
            Map.entry("You decide which source to open. You can stop at any time.", "由你决定打开哪个来源。你可以随时停止。"),
            Map.entry("Choose one source", "选择一个来源"),
            Map.entry("No lab access granted. You can look up a test or open a file without granting access.", "未获得化验数据权限。即使不授权，你仍可查询检测或打开文件。"),
            Map.entry("If you don’t see a test, check the original report. Availability depends on your device, providers and permissions.", "如果找不到某项检测，请核对原报告。可用性取决于设备、数据来源和权限。"),
            Map.entry("A temporary review", "临时查看"),
            Map.entry("Your data, your choice.", "你的数据，你做选择。"),
            Map.entry("You decide what to open", "由你决定打开什么"),
            Map.entry("Read the original report", "阅读原始报告"),
            Map.entry("No password recovery", "无法找回密码"),
            Map.entry("A copy for your Mac", "带到 Mac 的副本"),
            Map.entry("MEDIKA for Android works without a network permission, account or analytics.", "Android 版 MEDIKA 不需要网络权限、账号或分析服务。"),
            Map.entry("MEDIKA keeps your results and searches in memory. Closing a report, leaving MEDIKA or five minutes of inactivity clears it. During a save, the encrypted file and its code wait for the file picker. Android may close MEDIKA while you’re away.", "MEDIKA 将结果和查询保存在内存中。关闭报告、离开应用或闲置五分钟后会清除。保存期间，加密文件和编码会等待文件选择器。离开时 Android 可能会关闭 MEDIKA。"),
            Map.entry("Choose one FHIR file or grant read access to lab results in Health Connect. MEDIKA reads one selected source while the app is open. It never adds to Health Connect. Change access in Android settings at any time.", "选择一个 FHIR 文件，或授权健康连接读取化验结果。MEDIKA 仅在打开时读取一个所选来源，不会向健康连接写入数据。你可随时在 Android 设置中更改权限。"),
            Map.entry("An export includes only the test fields you review. Text can still identify you. Save the encrypted ZIP to a location you trust. The provider you choose may sync files off this device. Anyone with both the ZIP and code can read it.", "导出只包含你核对过的检测字段。文字仍可能暴露身份。请把加密 ZIP 保存到可信位置；你选择的服务商可能把文件同步到其他设备。同时拿到 ZIP 和编码的人都能读取内容。"),
            Map.entry("The code appears after saving. Keep it separate from the file. MEDIKA can’t retrieve it after you leave. Close this app when you’re done. Keyboard apps, accessibility services and file providers have their own privacy settings.", "编码会在保存后显示。请与文件分开保存。离开后 MEDIKA 无法找回编码。使用完毕后请关闭应用。输入法、辅助服务和文件提供者各有自己的隐私设置。"),
            Map.entry("MEDIKA can miss tests, flags or changes. It provides information to help you talk with your clinician. For a possible emergency, call local emergency services now.", "MEDIKA 可能漏掉检测、标注或变化。它提供的信息用于帮助你与医生沟通。如遇急症，请立即拨打当地急救电话。"),
            Map.entry("There’s too much data to check safely. Choose a smaller lab report.", "数据量过大，无法安全核对。请选择较小的化验报告。"),
            Map.entry("This isn’t a supported FHIR lab report. Check the original file and try a different export.", "这不是受支持的 FHIR 化验报告。请核对原文件并尝试另一种导出。")
    );

    private static final Map<String, String> MONTHS = Map.ofEntries(
            Map.entry("Jan", "1"), Map.entry("Feb", "2"), Map.entry("Mar", "3"),
            Map.entry("Apr", "4"), Map.entry("May", "5"), Map.entry("Jun", "6"),
            Map.entry("Jul", "7"), Map.entry("Aug", "8"), Map.entry("Sep", "9"),
            Map.entry("Oct", "10"), Map.entry("Nov", "11"), Map.entry("Dec", "12"));

    private Strings() {}

    static String of(String value) {
        if (value == null) return null;
        String text = value.replace("MEDIKA", "MEDIKA").replace("medika.", "MEDIKA.");
        if (!Boolean.getBoolean("medika.zh") && !Locale.getDefault().getLanguage().equals("zh")) return text;
        String exact = ZH.get(text);
        if (exact != null) return exact;

        Matcher diff = DIFFERENCE.matcher(text);
        if (diff.matches()) {
            return "较 " + chineseDate(diff.group(3)) + (diff.group(2).equals("higher") ? " 高 " : " 低 ") + diff.group(1);
        }
        Matcher review = REVIEW_COUNT.matcher(text);
        if (review.matches()) {
            return "核对 " + review.group(1) + " 项结果";
        }
        Matcher selected = SELECTED_REVIEW.matcher(text);
        if (selected.matches()) {
            return "已选择 " + selected.group(1) + " 项 · 核对";
        }
        if (text.startsWith("Back to ")) return "返回" + text.substring(8);
        if (text.startsWith("‹  ")) return "‹  " + of(text.substring(3));
        if (text.startsWith("Reference checked ")) return "参考资料核对日期：" + text.substring(18);
        if (text.startsWith("Report range ")) return "报告范围 " + text.substring(13);
        if (text.startsWith("Low  ·  ")) return "偏低  ·  " + of(text.substring(8));
        if (text.startsWith("High  ·  ")) return "偏高  ·  " + of(text.substring(9));
        if (text.startsWith("Low (")) return "偏低（" + text.substring(5).replace(")", "）");
        if (text.startsWith("High (")) return "偏高（" + text.substring(6).replace(")", "）");
        if (text.endsWith(" TESTS")) return text.substring(0, text.length() - 6) + " 项检测";
        if (text.endsWith(" TEST")) return text.substring(0, text.length() - 5) + " 项检测";
        if (text.startsWith("Include ")) {
            String rest = text.substring(8);
            int comma = rest.indexOf(", ");
            if (comma > 0) return "包含 " + of(rest.substring(0, comma)) + rest.substring(comma);
            return "包含 " + rest;
        }
        if (text.startsWith(" ")) return text;

        return chineseDate(text);
    }

    private static String chineseDate(String text) {
        Matcher m = DATE.matcher(text);
        StringBuffer out = new StringBuffer();
        while (m.find()) {
            String month = MONTHS.get(m.group(1));
            if (month == null) continue;
            m.appendReplacement(out, Matcher.quoteReplacement(
                    m.group(3) + "年" + month + "月" + m.group(2) + "日"));
        }
        m.appendTail(out);
        return out.toString();
    }
}
