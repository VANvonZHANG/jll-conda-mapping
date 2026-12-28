import json
import re
import tomllib
from urllib.error import HTTPError

PLATFORM = "x86_64-linux-gnu"
TARGET = {"arch": "x86_64", "os": "linux", "libc": "glibc"}


def select_artifact(variants):
    matches = [v for v in variants if TARGET.items() <= v.items()]
    if not matches:
        return {"unresolved": "No artifact for the target platform"}
    selectors = set().union(*matches) - TARGET.keys() - {"git-tree-sha1", "download", "lazy"}
    if selectors or len(matches) != 1:
        return {"unresolved": "Unselected artifact variants: " + ", ".join(sorted(selectors))}
    return {"artifact_tree": matches[0]["git-tree-sha1"]}


def wrapper_products(text):
    declarations = re.findall(
        r'^JLLWrappers\.@declare_(library|executable|file)_product\((\w+)(?:, "([^"$\\]+)")?\)$',
        text, re.MULTILINE,
    )
    initializers = re.findall(
        r'^\s*JLLWrappers\.@init_(library|executable|file)_product\(\s*(\w+),\s*'
        r'"([\w./+-]+)"\s*,?\s*(?:RTLD_\w+(?:\s*\|\s*RTLD_\w+)*,?\s*)?\)',
        text, re.MULTILINE,
    )
    paths = {(kind, name): path for kind, name, path in initializers}
    count = len(declarations)
    if text.count("@declare_") != count or text.count("_product(") != 2 * count:
        return []
    if len(paths) != count or len(initializers) != count:
        return []
    if len({name for _, name, _ in declarations}) != count:
        return []
    products = []
    for kind, name, soname in declarations:
        if (kind, name) not in paths:
            return []
        item = {"kind": kind, "name": name, "path": paths[kind, name]}
        if soname:
            item["soname"] = soname
        products.append(item)
    return products


def manifest_build(data, tree):
    if data["format_version"] != "1.0" or data.get("platform_augmentation_code"):
        return {}
    builds = [b for b in data["builds"] if b["platform"] == PLATFORM]
    if len(builds) != 1:
        return {}
    build = builds[0]
    if build["artifact"]["treehash"] != "sha1:" + tree:
        raise ValueError("JLL.toml and Artifacts.toml disagree")
    products = []
    for p in build["products"]:
        if p["type"] not in {"library", "executable", "file"}:
            return {}
        item = {"kind": p["type"], "name": p["name"], "path": p["path"]}
        if p.get("soname"):
            item["soname"] = p["soname"]
        products.append(item)
    result = {"products": products, "declaration": "JLL.toml"}
    if build.get("src_version"):
        result["upstream_version"] = build["src_version"]
    sources = build.get("sources", [])
    if len(sources) == 1 and "url" in sources[0]:
        result["upstream_url"] = sources[0]["url"]
        if sources[0].get("treehash", "").startswith("sha1:"):
            result["upstream_tree"] = sources[0]["treehash"][5:]
    return result


def read_jll(pin, general, fetch):
    name, version, commit = pin["name"], pin["version"], pin["commit"]
    raw = "https://raw.githubusercontent.com"
    registry = f"{raw}/JuliaRegistries/General/{general}/jll/{name[0]}/{name}"
    package = tomllib.loads(fetch(f"{registry}/Package.toml").decode())
    versions = tomllib.loads(fetch(f"{registry}/Versions.toml").decode())
    repo = f"JuliaBinaryWrappers/{name}.jl"
    expected = f"https://github.com/{repo}"
    if package["name"] != name or package["repo"].removesuffix(".git") != expected:
        raise ValueError(f"Unexpected General entry for {name}")
    tree = versions[version]["git-tree-sha1"]
    revision = json.loads(fetch(f"https://api.github.com/repos/{repo}/commits/{commit}"))
    if revision["sha"] != commit or revision["commit"]["tree"]["sha"] != tree:
        raise ValueError(f"General source tree mismatch for {name} {version}")

    base = f"{raw}/{repo}/{commit}"
    artifact = name.removesuffix("_jll")
    variants = tomllib.loads(fetch(f"{base}/Artifacts.toml").decode())[artifact]
    result = {
        **pin, "uuid": package["uuid"], "source_tree": tree, "platform": PLATFORM,
        "artifact": artifact, "products": [], **select_artifact(variants),
    }
    if "unresolved" in result:
        return result
    try:
        data = tomllib.loads(fetch(f"{base}/JLL.toml").decode())
    except HTTPError as error:
        if error.code != 404:
            raise
        wrapper = fetch(f"{base}/src/wrappers/{PLATFORM}.jl").decode()
        result.update(declaration="wrapper", products=wrapper_products(wrapper))
    else:
        if data["name"] != artifact or data["version"] != version:
            raise ValueError(f"Unexpected JLL.toml identity for {name}")
        result.update(manifest_build(data, result["artifact_tree"]))
    if not result["products"]:
        result["unresolved"] = "Incomplete or unsupported static declarations"
    return result
