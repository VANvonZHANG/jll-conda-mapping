# jll-conda-mapping

[English](README.md) · [路线图](ROADMAP.zh-CN.md) · [开发票](https://github.com/VANvonZHANG/jll-conda-mapping/issues)

Julia JLL 需要的文件由哪个 conda-forge 构建提供？本项目按动态库、命令和资源文件查找提供者。首个目标平台是使用 glibc 的 Linux x86-64。

例如，[Wflow.jl 的锁文件](https://github.com/Deltares/Wflow.jl/blob/556d70a190715cfc7acd91ea2fba04fdc57617a1/pixi.lock)同时包含 `harfbuzz` 和 `libharfbuzz`。[HarfBuzz_jll 包装器](https://github.com/JuliaBinaryWrappers/HarfBuzz_jll.jl/blob/cf6e352dd14916a3ae36fe894c38368685bafc77/src/wrappers/x86_64-linux-gnu.jl)声明的三个库都由后者提供。只查同名包会漏掉真正的文件归属。

## 进度与范围

从[名称表](mappings/v1/conda-forge.json)、[精确索引](mappings/v1/index.json)和[覆盖报告](mappings/v1/coverage.json)开始。[查询指南](docs/queries.md)介绍如何在同一个提交上按 JLL、构建或产品查询。

[离线调查](docs/survey.md)在 642 个有同名 Conda 包的 JLL 中找到了 [516 个有路径线索的 JLL](survey/conda-forge.json)。其中 427 个由单个构建声明全部路径，13 个需合看多个包，76 个只命中部分路径。运行 `pixi run --locked survey --jll HarfBuzz_jll` 可查[逐项结果](survey/results.json)。路径命中不能证明兼容，也不授予复用批准。

[在线刷新](docs/refresh.md)会检查 General 中每个 JLL 最新的稳定版，并在[抽样包](docs/channel.md)范围内查找新构建。覆盖报告按当前版本统计，历史样例另计。大多数渠道构建和历史 JLL 版本尚未扫描。[人工规则](docs/rules.md)保留自动匹配结果和修改依据。[维护工作流](.github/workflows/refresh.yml)每日检查一次，每周复查新构建的 Conda 文件清单。有变化且校验通过时才提交。

[兼容性证据](docs/evidence.md)按确切版本、构建和产品组合查询。运行证据还要匹配 Julia 构建、环境、调用方和工作负载。检查通过不代表获得复用批准。可离线重放 [Zstd 与 Libiconv 的接口和依赖对照](docs/qualification.md)。

[签名审核记录](docs/reviews.md)单独保存批准和撤销决定。本版本没有官方审核密钥或正式批准。重读旧映射时，已知撤销仍然生效。

按[五个项目的固定版本](projects/pins.json)复查六个 Linux 环境。[项目报告](projects/report.json)列出调用方、产品路径、实际文件归属和未能选择的变体。共享制品树只计一次。没有运行项目或测量节省量。详见[重放方法](docs/projects.md)。

用 [`pixi run --locked metadata SHA256`](docs/metadata.md) 在线读取项目锁定的单个 `.conda` 包的文件清单。该命令只请求归档目录和元数据。它不验证链接目标、执行权限或整包摘要。常规刷新和项目扫描只读元数据。需要整包检查时，显式传入 `--verify-archives`。只有经过验证的清单才计入 v1 文件覆盖率。

[元数据对照](docs/comparison.md)找到了已验证项目报告选中的全部 162 条首个路径归属记录。538 个锁定构建中仍有 55 个未取得清单。未运行任何项目。

[Conda 普查](docs/conda-census.md)统计了 conda-forge 主标签 `linux-64` 索引中的 844,318 个归档。[构建选择](docs/conda-census.md#select-builds)将范围缩小到 108,867 个归档，两个步骤都不读取包内文件清单。已验证的文件归属仍限于抽样构建。

[归属查询](docs/discovery-refresh.md)在首批 32 个归档中读到 16 份现代格式清单。[历史批次](docs/historical-batches.md)另读到 4 份旧版本清单。两批合计 20 个旧格式归档，均未发起请求。可[离线查询提供者](docs/providers.md)。定时任务的范围和批准记录均未改变。

[清单采集](docs/campaign.md)已读完 65 个优先构建。与试读结果合并后，固定的 General 扫描中，4,947 个产品有 94 个找到了候选路径，涉及 32 个 JLL。其中 25 个 JLL 各有一个构建声明了全部所需产品，其余 7 个只匹配了一部分。运行兼容性和复用批准仍待核实。

[精确比对](docs/qualification.md#check-project-demand-against-measured-pairs)涵盖 67 个库。按项目、环境和库划分的 299 条记录都缺少与该组合完全相符的静态报告。

在一次[隔离的 Julia 对照试验](docs/trial.md)中，Zstd_jll 1.5.7+2 与 conda-forge zstd 1.5.7 hb78ec9c_7 的库都还原了同一条消息，也都拒绝了损坏帧。项目锁定的 1.5.7+1 仍未实测。用 `--recorded` 可离线复核记录。再次运行试验需要显式授权。

## 重放映射

在安装了 Pixi、GNU readelf 和 C 编译器的 Linux x86-64 上，从仓库根目录运行以下命令。

```sh
pixi run --locked test
pixi run --locked generate
pixi run --locked views
pixi run --locked qualify
pixi run --locked projects
pixi run --locked compare-projects
pixi run --locked conda-census
pixi run --locked manifest-batch --replay priority
pixi run --locked campaign
pixi run --locked coverage
pixi run --locked survey
pixi run --locked exact
pixi run --locked trial
pixi run --locked trial --recorded
git diff --exit-code -- sample/candidates.json mappings/v1
```

环境准备好后，重放只用本地元数据。在干净的工作区中，最后一条命令不会显示差异。[注册表扫描](docs/registry.md)、[原始样例](sample/README.md)和[补充文件清单](docs/channel.md)分别提供在线更新命令。

## 如何解读匹配结果

候选表示找到了可能的提供者。即使文件齐全，接口和运行时兼容性仍需验证。复用前，使用方还要核对具体构建、适用证据、批准记录和本机环境。本项目不安装软件，也不更改环境。

映射通过 GitHub 提供静态 JSON。读取名称索引和精确记录时，使用同一个 Git 提交，也可以离线保存该版本。读取 JSON 无需 Julia、Python 或 Pixi。开发者通过 Pixi 运行 Python 生成器。

## 数据来源与许可

[Julia General](https://github.com/JuliaRegistries/General) 提供 JLL 版本和源码树标识。[JuliaBinaryWrappers](https://github.com/JuliaBinaryWrappers) 提供 Artifact 和产品声明。[conda-forge](https://conda.anaconda.org/conda-forge/linux-64/) 提供构建信息和文件清单。

原创代码采用 [MIT 许可证](LICENSE)。生成记录注明来源，第三方材料仍适用上游条款。项目仅保留映射元数据。常规扫描不执行第三方包代码或构建脚本。

开发票、拉取请求、代码和提交说明使用英文。更新 README 或路线图时，请同步两个语言版本。
