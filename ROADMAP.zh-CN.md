# 路线图

[English](ROADMAP.md) · [项目说明](README.zh-CN.md)

A 至 D 阶段已合入主分支。当前版本包含 E 阶段的[真实项目复查](docs/projects.md)。五个项目按原始锁文件逐环境重放。批准和运行验证仍待完成。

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
