import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

from .conda import read_build
from .julia import read_jll


def fetch(url):
    with urlopen(url, timeout=60) as response:
        return response.read()


def collect(pins):
    general = pins["general_commit"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        jlls = [pool.submit(read_jll, p, general, fetch) for p in pins["jlls"]]
        builds = [pool.submit(read_build, key, sha, fetch) for key, sha in pins["builds"].items()]
        return {
            "general_commit": general,
            "jlls": [j.result() for j in jlls],
            "builds": [b.result() for b in builds],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Rebuild the original inventories from complete archives")
    parser.add_argument("--verify-archives", action="store_true", required=True)
    parser.parse_args()
    pins = json.loads(Path("sample/pins.json").read_text())
    snapshot = collect(pins)
    Path("sample/inputs.json").write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n")
