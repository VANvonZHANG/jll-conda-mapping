# 路线图

[English](ROADMAP.md) · [项目说明](README.zh-CN.md)

H 阶段扩大了清单覆盖范围，并实测了一组动态库。[项目复查](docs/projects.md)保留了五个项目的原始锁定结果。尚未运行项目工作负载，也没有批准任何复用。

## A. 首次重放

固定输入能重放相同的 JSON，区分匹配、未命中和未知变体。

- [A1+A2 · #1](https://github.com/VANvonZHANG/jll-conda-mapping/issues/1) 用 Pixi 运行测试，定义候选格式
- [A3+A4 · #2](https://github.com/VANvonZHANG/jll-conda-mapping/issues/2) 读取固定版本的 JLL 需求和 conda-forge 文件归属
- [A5+A6 · #3](https://github.com/VANvonZHANG/jll-conda-mapping/issues/3) 生成并重放首批产品匹配结果

## B. 扩大覆盖

分别报告注册数、平台适用数、候选数、文件完整覆盖数和待处理项。披露未扫描的版本，评估全量扫描成本。

- [B1+B2 · #4](https://github.com/VANvonZHANG/jll-conda-mapping/issues/4) 枚举已注册 JLL 并解析不同声明格式
- [B3+B4 · #5](https://github.com/VANvonZHANG/jll-conda-mapping/issues/5) 建立产品反向索引，表达拆包关系
- [B5+B6 · #6](https://github.com/VANvonZHANG/jll-conda-mapping/issues/6) 发布两层 JSON 并报告覆盖范围

## C. 持续维护

每日发现新构建。中断重试不重复记录，失败时保留上次完整结果，无变化时不提交。

- [C1+C6 · #7](https://github.com/VANvonZHANG/jll-conda-mapping/issues/7) 增量重算并恢复中断的更新
- [C3 · #8](https://github.com/VANvonZHANG/jll-conda-mapping/issues/8) 按范围应用有来源的 TOML 修正规则
- [C2+C4+C5 · #9](https://github.com/VANvonZHANG/jll-conda-mapping/issues/9) 每日检查，仅提交通过一致性验证的变更

## D. 兼容性证据

每项批准都要能追溯到[适用证据](docs/evidence.md)和[接口及依赖检查](docs/qualification.md)。保留反例。读取旧数据时也要落实[已知撤销](docs/reviews.md)。

- [D1+D4 · #10](https://github.com/VANvonZHANG/jll-conda-mapping/issues/10) 记录有适用范围的证据和反例
- [D2+D3 · #11](https://github.com/VANvonZHANG/jll-conda-mapping/issues/11) 对照已有证据检查接口和依赖
- [D5+D6 · #12](https://github.com/VANvonZHANG/jll-conda-mapping/issues/12) 审核批准，验证来源并落实撤销

## E. 真实项目复查

保持原始锁文件，分列候选、文件覆盖、批准、实际可用和未检查的情况。候选归档大小和实测节省分开报告。

- [E · #13](https://github.com/VANvonZHANG/jll-conda-mapping/issues/13) 重放公开锁文件并报告实际覆盖情况

## F. 优先读取元数据

[常规扫描](docs/refresh.md)只读取元数据，记录未取得的清单。完整归档检查需要显式选择。清单中的路径不能单独证明链接目标、执行权限或整包完整性。

可[重放对照结果](docs/comparison.md)，核对六个环境中的传输量和产品归属。

- [F1 · #31](https://github.com/VANvonZHANG/jll-conda-mapping/issues/31) 通过 HTTP 分段请求读取 Conda 文件清单
- [F2 · #32](https://github.com/VANvonZHANG/jll-conda-mapping/issues/32) 按锁定的归档摘要复用文件元数据
- [F3 · #33](https://github.com/VANvonZHANG/jll-conda-mapping/issues/33) 按需读取固定版本的 Julia 产品声明
- [F4 · #34](https://github.com/VANvonZHANG/jll-conda-mapping/issues/34) 区分清单声明、文件验证、二进制检查和运行证据
- [F5 · #35](https://github.com/VANvonZHANG/jll-conda-mapping/issues/35) 常规扫描只读元数据，按需显式读取完整归档
- [F6 · #36](https://github.com/VANvonZHANG/jll-conda-mapping/issues/36) 对照五个固定项目的覆盖情况和传输量

## G. Conda 全量发现与规模化覆盖

先普查 conda-forge 主标签下完整的 `linux-64` 索引。`noarch` 不计入这次普查的分母。分开统计包名、版本、构建变体和归档文件名。索引告诉我们有哪些构建，读取文件清单后才能知道它们声明了哪些路径。

优先选择近期版本的变体和历史锁定构建。先小批试读并测算成本，再扩大规模。复用 F 阶段的分段读取和缓存。分别报告声明的提供者、已验证文件和未检查项。候选不能授予复用批准。预算和增量重放通过审查前，定时任务沿用现有范围。

可[离线重放 G1 普查和 G2 构建选择](docs/conda-census.md)。可[重放 G3 限量试读](docs/manifest-pilot.md)。G4 支持[分批续读](docs/manifest-batches.md)。G5 支持[离线归属查询](docs/providers.md)。G6 支持[增量核对](docs/discovery-refresh.md)。可[重放 G7 历史批次](docs/historical-batches.md)。扩大采集范围仍需单独决定。

- [G1 · #44](https://github.com/VANvonZHANG/jll-conda-mapping/issues/44) 普查 conda-forge 完整的 linux-64 索引
- [G2 · #45](https://github.com/VANvonZHANG/jll-conda-mapping/issues/45) 选择近期版本的构建变体和历史锁定的确切归档
- [G3 · #46](https://github.com/VANvonZHANG/jll-conda-mapping/issues/46) 限量试读文件清单，测算采集预算
- [G4 · #47](https://github.com/VANvonZHANG/jll-conda-mapping/issues/47) 分批读取文件声明，支持断点续扫
- [G5 · #48](https://github.com/VANvonZHANG/jll-conda-mapping/issues/48) 按产品路径和 SONAME 反查声明中的提供者
- [G6 · #49](https://github.com/VANvonZHANG/jll-conda-mapping/issues/49) 处理渠道变动，离线重放覆盖结果
- [G7 · #50](https://github.com/VANvonZHANG/jll-conda-mapping/issues/50) 在实测预算内回填历史变体

## H. 扩大清单覆盖范围并验证动态库复用

[G 阶段的选择结果](docs/conda-census.md#select-builds)包含 108,867 个归档。其中 4 个缺少读取器可用的归档标识。其余 108,863 个中有 30,944 个使用暂不支持的旧格式。[试读](docs/manifest-pilot.md)已取得 16 份现代格式清单。历史版本的观察结果单独统计。

先读取可能提供缺失文件的近期构建。用项目证据决定读取顺序，只有声明路径匹配 JLL 需求时才计入候选。达到预算上限就停止，审查结果后再决定是否扩大定时扫描范围。

- [H1 · #59](https://github.com/VANvonZHANG/jll-conda-mapping/issues/59) 针对尚未匹配的 JLL 产品，限量读取一批近期构建的清单。
- [H2 · #60](https://github.com/VANvonZHANG/jll-conda-mapping/issues/60) 支持跨批次续读，累计统计中断和重试在内的总开销。
- [H3 · #61](https://github.com/VANvonZHANG/jll-conda-mapping/issues/61) 按 JLL 和产品统计候选覆盖情况，列出冲突和缺口。
- [H4 · #62](https://github.com/VANvonZHANG/jll-conda-mapping/issues/62) 核对常用候选构建的确切文件归属、动态库接口和依赖。
- [H5 · #63](https://github.com/VANvonZHANG/jll-conda-mapping/issues/63) 在隔离的 Julia 工作负载中对照原生库与候选库。

[清单采集与覆盖报告](docs/campaign.md)可离线重放试读批次和全部三页优先构建。[静态比对](docs/qualification.md)用固定证据核对 H3 候选。[Julia 对照试验](docs/trial.md)实测了一组固定的 `libzstd`，两份库都通过了压缩解压测试并拒绝了损坏帧。项目锁定的是另一个 JLL 版本。运行试验需要显式启用。即使试验通过，也要单独批准才能在测试范围内复用。
