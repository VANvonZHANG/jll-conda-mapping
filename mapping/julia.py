import io
import json
import re
import tarfile
import tomllib
from urllib.error import HTTPError

PLATFORM = "x86_64-linux-gnu"
TARGET = {"arch": "x86_64", "os": "linux", "libc": "glibc"}
ANY_WRAPPER = "src/wrappers/any.jl"
WRAPPER = f"src/wrappers/{PLATFORM}.jl"


def select_artifact(variants, *, include_download=False):
    if isinstance(variants, dict):
        if variants.keys() - {"git-tree-sha1", "download", "lazy"}:
            return {"unresolved": "Unsupported artifact selectors"}
        selected = variants
    else:
        matches = [v for v in variants if TARGET.items() <= v.items()]
        if not matches:
            return {"unresolved": "No artifact for the target platform"}
        selectors = set().union(*matches) - TARGET.keys() - {"git-tree-sha1", "download", "lazy"}
        if selectors or len(matches) != 1:
            return {"unresolved": "Unselected artifact variants: " + ", ".join(sorted(selectors))}
        selected = matches[0]
    result = {"artifact_tree": selected["git-tree-sha1"]}
    downloads = selected.get("download")
    if include_download and isinstance(downloads, list) and downloads:
        result["download"] = downloads[0]
    return result


def legacy_products(text):
    exports = re.findall(r"^export (.+)$", text, re.MULTILINE)
    names = [name.strip() for line in exports for name in line.split(",")]
    paths = re.findall(r"^const (\w+)_splitpath = (.+)$", text, re.MULTILINE)
    if not names or len(names) != len(paths) or set(names) != {name for name, _ in paths}:
        return []
    products = []
    for name, value in paths:
        if not re.fullmatch(r'\["[\w.+-]+"(?:,\s*"[\w.+-]+")*\]', value):
            return []
        parts = json.loads(value)
        if "." in parts or ".." in parts:
            return []
        item = {"name": name, "path": "/".join(parts)}
        soname = re.search(rf'^const {name} = "([\w.+-]+)"$', text, re.MULTILINE)
        if soname and f"{name}_handle = C_NULL" in text:
            item.update(kind="library", soname=soname[1])
        elif f"function {name}(f::Function" in text:
            item.update(kind="executable")
        else:
            return []
        products.append(item)
    return products


def wrapper_products(text):
    if "@declare_" not in text:
        return legacy_products(text)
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


def manifest_build(data, tree, platform=PLATFORM):
    if data["format_version"] != "1.0" or data.get("platform_augmentation_code"):
        return {}
    builds = [b for b in data["builds"] if b["platform"] == platform]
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

    def read(path):
        try:
            return fetch(f"{raw}/{repo}/{commit}/{path}")
        except HTTPError as error:
            if error.code != 404 or path != "JLL.toml":
                raise
            return None

    return declarations({**pin, "uuid": package["uuid"], "source_tree": tree}, read)


def declarations(identity, read, *, include_download=False):
    artifact = identity["name"].removesuffix("_jll")
    variants = tomllib.loads(read("Artifacts.toml").decode())[artifact]
    result = {
        **identity, "platform": PLATFORM,
        "artifact": artifact, "products": [], **select_artifact(variants, include_download=include_download),
    }
    if "unresolved" in result:
        return result
    universal = isinstance(variants, dict)
    manifest = read("JLL.toml")
    if manifest is None:
        wrapper = read(ANY_WRAPPER if universal else WRAPPER).decode()
        result.update(declaration="wrapper", products=wrapper_products(wrapper))
    else:
        data = tomllib.loads(manifest.decode())
        if data["name"] != artifact or data["version"] != identity["version"]:
            raise ValueError(f"Unexpected JLL.toml identity for {artifact}")
        result.update(manifest_build(data, result["artifact_tree"], "any" if universal else PLATFORM))
    if not result["products"]:
        result["unresolved"] = "Incomplete or unsupported static declarations"
    return result


def check_source(uuid, jll):
    failure = jll.get("unresolved")
    if failure in {"Invalid package archive", "Project identity differs from General",
                   "Missing or invalid project identity", "Unsupported package metadata entry"}:
        raise ValueError(f"{uuid}: {failure}")


def read_tree(uuid, entry, fetch, *, include_download=False):
    url = f"https://storage.julialang.net/package/{uuid}/{entry['source_tree']}"
    identity = {
        "uuid": uuid, "name": entry["name"], "version": entry["version"],
        "source_tree": entry["source_tree"], "source_url": url,
    }
    unknown = {
        **identity, "platform": PLATFORM, "artifact": entry["name"].removesuffix("_jll"),
        "products": [],
    }
    archive = fetch(url)
    files = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r|gz") as package:
            for member in package:
                path = member.name.removeprefix("./")
                if path not in {"Project.toml", "Artifacts.toml", "JLL.toml", WRAPPER, ANY_WRAPPER}:
                    continue
                if path in files or not member.isfile() or member.size > 16 * 1024 * 1024:
                    return {**unknown, "unresolved": "Unsupported package metadata entry"}
                files[path] = package.extractfile(member).read()
        try:
            project = tomllib.loads(files["Project.toml"].decode())
        except (ValueError, KeyError):
            return {**unknown, "unresolved": "Missing or invalid project identity"}
        if any(project.get(key) != identity[key] for key in ("uuid", "name", "version")):
            return {**unknown, "unresolved": "Project identity differs from General"}
        return declarations(identity, files.get, include_download=include_download)
    except (tarfile.TarError, EOFError, OSError):
        return {**unknown, "unresolved": "Invalid package archive"}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {**unknown, "unresolved": "Missing or invalid static declarations"}
