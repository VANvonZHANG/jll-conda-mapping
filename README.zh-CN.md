# jll-conda-mapping

[English](README.md) · [路线图](ROADMAP.zh-CN.md) · [开发票](https://github.com/VANvonZHANG/jll-conda-mapping/issues)

Julia JLL 需要的文件由哪个 conda-forge 构建提供？本项目按动态库、命令和资源文件查找提供者。首个目标平台是使用 glibc 的 Linux x86-64。

例如，[Wflow.jl 的锁文件](https://github.com/Deltares/Wflow.jl/blob/556d70a190715cfc7acd91ea2fba04fdc57617a1/pixi.lock)同时包含 `harfbuzz` 和 `libharfbuzz`。[HarfBuzz_jll 包装器](https://github.com/JuliaBinaryWrappers/HarfBuzz_jll.jl/blob/cf6e352dd14916a3ae36fe894c38368685bafc77/src/wrappers/x86_64-linux-gnu.jl)声明的三个库都由后者提供。只查同名包会漏掉真正的文件归属。

## 进度与范围

[首批样例](sample/candidates.json)包含 6 个 JLL 和 7 个 conda-forge 构建。其中 5 个 JLL 至少有一个候选构建覆盖全部声明产品。HDF5 缺少选择变体的条件，结果仍为未知。扩大覆盖范围、每日更新和兼容性审核均在计划中。

## 重放样例

在安装了 Pixi 的 Linux x86-64 上，从仓库根目录运行以下命令。

```sh
pixi run --locked test
pixi run --locked generate
git diff --exit-code -- sample/candidates.json
```

环境准备好后，重放只用[本地元数据](sample/inputs.json)。在干净的工作区中，最后一条命令不会显示差异。在线更新输入请参阅[采集说明](sample/README.md)，字段定义见 [JSON Schema](schema/candidates-v1.json)。

## 如何解读匹配结果

候选表示找到了可能的提供者。即使文件齐全，接口和运行时兼容性仍需验证。复用前，使用方还要核对具体构建、适用证据、批准记录和本机环境。本项目不安装软件，也不更改环境。

计划通过 GitHub 发布静态 JSON。读取名称索引和精确记录时，使用同一个 Git 提交，也可以离线保存该版本。读取 JSON 无需 Julia、Python 或 Pixi。开发者通过 Pixi 运行 Python 生成器。

## 数据来源与许可

[Julia General](https://github.com/JuliaRegistries/General) 提供 JLL 版本和源码树标识。[JuliaBinaryWrappers](https://github.com/JuliaBinaryWrappers) 提供 Artifact 和产品声明。[conda-forge](https://conda.anaconda.org/conda-forge/linux-64/) 提供构建信息和文件清单。

原创代码采用 [MIT 许可证](LICENSE)。生成记录注明来源，第三方材料仍适用上游条款。项目仅保留映射元数据。常规扫描不执行第三方包代码或构建脚本。

开发票、拉取请求、代码和提交说明使用英文。更新 README 或路线图时，请同步两个语言版本。
