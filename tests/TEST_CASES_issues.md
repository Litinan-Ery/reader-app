# 测试发现问题记录（2026-08-01）

## 问题 1（中优先级）· B-04：后端 parse_file 缺少扩展名白名单
- **现象**：`parse_file` 传入 `.docx`（伪文件）时被当作 TXT 解析，返回二进制内容块。
- **影响**：App 层 `loadDocument` 有扩展名守卫，用户路径不可达；但后端 API 无校验，
  未来接 Chrome/其它入口时可能引入脏内容。
- **建议**：`server._parse_file` 增加扩展名白名单（txt/md/markdown/pdf），未知扩展返回
  INVALID_PARAMS 错误。

## 问题 2（中优先级）· F-03：App 被强杀时后端进程残留
- **现象**：`pkill` 杀掉 App 主进程后，子进程 `backend.server` 成为孤儿继续运行
  （实测残留 3 个，累计存活 30+ 分钟）。
- **影响**：正常退出（Cmd+Q/退出按钮）路径无残留；异常终止会堆积后端进程并占用内存
  （每个约 2.7GB 峰值）。
- **建议**：后端增加父进程存活监控（定期检查父 PID，父死则退出）；或 App 使用
  `process.terminationHandler` 保证退出时回收子进程。

## 观察项（非缺陷）
- B-03 测试脚本断言大小写错误（`Native PDF` vs `native PDF`），实际功能正常。
- G-04 非法来源返回"结果内错误"（description=None + error 字段）而非 JSON-RPC 错误，
  属设计行为（优雅降级）。
- 进度行"剩余时间"与完成态"用时"未显示（活跃链路无 ETA 数据，见 TEST_CASES.md 已开发/未开发表）。
- 当前电池供电，视觉 7s/首段等性能数值仅供功能参考；性能验收需交流电复测。
