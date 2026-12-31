# 通用工具箱：修复与验收

入口：`/toolbox/`。本轮只改通用工具箱的计算与结果状态，不改变 LaTeX、账户、私有服务、Cloudflare 发布的既有门禁。

| 问题 | 修复及回归 |
| --- | --- |
| 不存在的日期时间被 JavaScript 自动转到下月 | Unix 时间戳反算先校验公历日期、时间和时区；日期加减若跨出四位年份，返回明确错误。 |
| 0.1 GiB 与 0.2 GiB 合计误判超过 0.3 GiB | 十进制定点整数累加、比较和相减；最后才转换为报告的数值，保留原字段。 |
| 换算中间值溢出，结果其实可表示 | 先算单位比再乘；覆盖超大值同单位、英里转千米。 |
| JSON 数组连续删除的补丁不能顺序应用 | 先处理公共位置，从末尾删除多余元素，或从尾端顺次新增；回归逐条执行删除并比对目标。 |
| 返回页面时留着旧状态，异步结果可能跨工具更新 | 离页使旧请求失效并释放临时输出；恢复时重置操作状态，剪贴板回执与 Markdown 导出状态随当前输入。 |

## 如何验证

```sh
node scripts/test-rhmath-toolbox.mjs
node scripts/test-rhmath-research-hub.mjs
node scripts/build-rh.mjs
python -m http.server 8000 --bind 127.0.0.1 -d dist-rh
# 另开终端：需要 Playwright 与 Chromium
python scripts/test-rhmath-toolbox-browser.py http://127.0.0.1:8000 --bundled
```

浏览器脚本枚举实际目录，检查工具表单和深链接，并运行纯本机计算默认示例及选定的 Worker、图像、PDF、Markdown、下载和离页恢复操作。打开了全部目录入口不等于实际运行了全部工具。私有 OCR、在线模型、账号与存储后端、媒体录制或转写等需要服务或用户权限的功能不属于这项浏览器检查。

截至 2026-12-31 核验，线上站点仍是 2026-11-29 的部署，通用工具箱入口返回 404。已核对的[生产发布记录](https://github.com/sqrs1221/ruoshui-website/actions/runs/49837839478)中，整站构建通过，但浏览器 XeLaTeX 与直接 SDK 字体验收未通过，发布任务没有运行。提交工具箱修复并不代表生产上线，不能据此跳过现有门禁。

[Siglum ICU 候选运行](https://github.com/sqrs1221/ruoshui-website/actions/runs/50044648321)已取得重编 WASM 的八项探针结果及同批三份格式。本轮增加同一运行的格式和编译器配对检查，以及实际共享／隔离工作台的 Chromium PDF 冷启动和引擎切换验证。该候选仅在 CI 临时目录运行，不替换生产资源；候选烟测不替代生产门禁。

二维码扫描：实测部分 Chromium 没有原生 `BarcodeDetector`。新增固定版本与摘要的本地二维码解码器，放在独立 Worker 中，限制输入文件、像素和执行时间，不上传图片。备用模式识别单码；多码识别仍依赖浏览器原生支持。

候选工作台还独立核对双页 PDF 文本框与实际 SyncTeX 的两个源行坐标。仅临时构建允许通过现有严格头部校验的标准 XeTeX XDV 原点；生产解析策略不变。完整工程浏览器门禁仍需单独通过。

录屏在无显示捕获能力或缺少许可时提供中文原因；无真实可选屏幕的无头环境未将录屏媒体输出记为通过。语音朗读仍仅使用设备的本地语音，未安装语音包时不回退云端。

中文整书候选：在实际工作台重现默认 ctexbook 找不到 Fandol 后，CI 临时环境从 [CTAN Fandol 原包](https://ctan.org/pkg/fandol)逐件核验六款未改动字体，并保留原许可与说明。字体挂入内核虚拟字体目录，不注入用户工程附件。本地已用无手动字体附件的多文件 ctexbook 生成 PDF，并从 PDF 读回章节和公式引用标记；生产资源与完整试卷门禁仍需独立验收。

WASM 发布体积诊断：32,287,337 字节的实际候选不可直接放入 Pages 的 25 MiB 单文件预算。固定 gzip 参数后，历史候选压缩至 12,713,001 字节；本地 Chromium 在正确的 Content-Encoding 和 MIME 下读回原始 SHA-256，并通过 WebAssembly.compileStreaming。缺少编码头或改动字节均拒绝。此证据只检验传输方案，不配置 Cloudflare、正式资产 URL 或生产开关。
