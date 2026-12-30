"""Restore the two signed releases from pinned branches, publish and verify in order.
Run from a clean directory with bridge/ and latest/ checked out at COMMITS.
A dry run (--baseline PATH) uses no credentials or network. Publication requires --publish.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

REPO = "896672459-pixel/guandan-game"
BASE = "08ebb414cdc12f622dd767ae6e190e30d6201a2a6c8d03d6cf53fce1f3e2479e"
COMMITS = {"v1.00": "fb5a18a9ddff25cf70ea2047790d8955e4c61b26", "hall-v1.01": "66770c3fa21d2ed566f035bfdfa9d6c4247727bc"}
SUPERSEDED = {
    52800703156: "a468045d451eff724efba1706db29e4be48d655f",
    52801849225: COMMITS["v1.00"],
    52802321490: "621900545f5abffb42cd9e0ad827f1c639fba7fa",
    52810877064: COMMITS["hall-v1.01"],
}
NAMES = ("Guandan-V13.apk", "Guandan-PC.zip", "Guandan-Web-Standalone.html")
CHECKS = {
    "v1.00": ["f9fe2343df691beadc7bdfb8b4ef5d80ab6c7b6d54daa590cbd8d7d2169c7dd0","af7a35869e880fa946ac3b9f9b7bdc780bf63f6b1b1f1be1912fed8e00917e33","19c711d26ddd2642d348516803be751ef9680e1ac966afe929e187dc548997f0"],
    "hall-v1.01": ["691add581efbe1d57bb4e16476a83bed51cf698c08be270e1b08025880e4ca5b","71e8c223793bd923eb18fa7146f60e5eedeff378670f06fb33fda0215182b10c","b71e1eeecdb9dc64f354f29ddaefc379401af9a0dba4614c1eec409fc66b0bc7"],
}
EARLY = ["1dcc77c1f0c7d9d9403f3207d5c72a85f3193bce73f98bb5ca81d7a28859519c","d238c95ed401a69ce36f91c4052a65d29028317c061ca441c0d3faadf4c6d15a","9d2dd7fec237694b04e8481c34f607b875f642631adb43c0599dba1700d7af18"]
TARGET = "8b254b9d15dd8fb774f6015987a7b009744536da"
PREVIOUS = {"2b70f2ab9964e28bf53670bb339543d24866b8a3", "0978ca43bc3b5e081053f0a6c38e712cf6753d4e"}
API = "repos/" + REPO + "/"

def check(ok, message):
    if not ok:
        raise RuntimeError(message)

def gh(*args):
    return subprocess.check_output(["gh", *map(str,args)],timeout=150).decode("utf-8").strip()

def api(path):
    return json.loads(gh("api", API+path))

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def prepare(folder, tag, baseline, manifest):
    bundle = folder / "bundle"
    parts = sorted(bundle.glob("delta.part-*"))
    check(parts, "Missing patch")
    (bundle/"delta.bin").write_bytes(b"".join(p.read_bytes() for p in parts))
    subprocess.run([sys.executable, str(bundle/"apk_delta.py"), "apply", str(baseline), str(bundle), str(folder/NAMES[0])],check=True)
    subprocess.run([sys.executable, str(bundle/"release_from_apk.py"), str(folder)],check=True)
    for key, name, digest in zip(("android","pc","web"), NAMES, CHECKS[tag]):
        file = folder / name
        item = manifest[key]
        url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
        check(sha(file)==digest==item["sha256"] and file.stat().st_size==item["size"] and item["url"]==url, "Bad release "+name)
        print("OK", tag, name, digest)

def supersede():
    for run_id, expected in SUPERSEDED.items():
        path = "actions/runs/" + str(run_id)
        run = api(path)
        check(run["head_sha"]==expected and run["event"]=="push", "Unexpected run")
        if run["status"]=="queued":
            print("Superseding queued release", run_id)
            try:
                gh("api","-X","POST",API+path+"/cancel")
            except subprocess.CalledProcessError:
                if api(path)["status"]=="queued":
                    raise
        for _ in range(30):
            if api(path)["status"]=="completed":
                break
            time.sleep(3)
        else:
            raise RuntimeError("Concurrent release is still active")

def release(folder, tag):
    commit = COMMITS[tag]
    existing = next((r for r in api("releases?per_page=100") if r["tag_name"]==tag), None)
    files = [folder/n for n in NAMES]
    if existing:
        check(not existing["draft"] and not existing["prerelease"], "Release requires review")
        target = api("git/ref/tags/"+tag)["object"]["sha"]
        valid = {commit} if tag!="v1.00" else {SUPERSEDED[i] for i in (52800703156,52801849225,52802321490)}
        check(target in valid, "Unrelated tag")
        assets = {a["name"]:a for a in existing["assets"]}
        for idx,name in enumerate(NAMES):
            if name not in assets:
                gh("release","upload",tag,files[idx],"--repo",REPO)
            elif tag=="v1.00" and target==SUPERSEDED[52800703156] and assets[name].get("digest")=="sha256:"+EARLY[idx]:
                gh("release","upload",tag,files[idx],"--repo",REPO,"--clobber")
    else:
        gh("release","create",tag,*files,"--repo",REPO,"--target",commit,
           "--title","纸牌游戏大厅 V"+tag.split("v")[-1],"--notes-file",folder/"RELEASE.md","--latest=false")
    dest = folder/"verified"
    dest.mkdir(exist_ok=True)
    gh("release","download",tag,"--repo",REPO,"--dir",dest,"--clobber",*[s for n in NAMES for s in ("--pattern",n)])
    check([sha(dest/n) for n in NAMES]==CHECKS[tag],"Downloaded package mismatch for "+tag)
    print("Verified remote release",tag)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--baseline",type=Path)
    parser.add_argument("--publish",action="store_true")
    parser.add_argument("--supersede",action="store_true")
    args=parser.parse_args()
    root=Path.cwd()
    folders={tag:root/name for tag,name in zip(COMMITS,("bridge","latest"))}
    data=(root/"latest/github-version.json").read_text(encoding="utf-8-sig").strip().encode()+b"\n"
    check(hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()==TARGET,"Unexpected update manifest")
    record=json.loads(data)
    check(record["versionCode"]==157 and record["hall"]["versionCode"]==158,"Bad upgrade chain")
    baseline=args.baseline
    if not baseline:
        check(args.publish,"Provide a local --baseline for dry run")
        baseline=root/"old.apk"
        gh("release","download","v1.15","--repo",REPO,"--pattern",NAMES[0],"--output",baseline,"--clobber")
    check(sha(baseline)==BASE,"Wrong V1.15 baseline")
    for tag,folder in folders.items():
        prepare(folder,tag,baseline,record if tag=="v1.00" else record["hall"])
    if not args.publish:
        print("OK offline check")
        return
    path="contents/version.json"
    current=api(path+"?ref=main")["sha"]
    check(current in PREVIOUS|{TARGET},"Stop: unrelated main version")
    if args.supersede:
        supersede()
    for tag,folder in folders.items():
        release(folder,tag)
    current=api(path+"?ref=main")["sha"]
    if current!=TARGET:
        check(current in PREVIOUS,"Main changed, stopping")
        gh("api","-X","PUT",API+path,"-f","branch=main","-f","sha="+current,
           "-f","message=启用已核验的纸牌游戏大厅 V1.01 两阶段在线更新","-f","content="+base64.b64encode(data).decode(),"--silent")
    gh("release","edit","hall-v1.01","--repo",REPO,"--latest")
    check(base64.b64decode(api(path+"?ref=main")["content"])==data,"Published manifest mismatch")
    check(api("releases/latest")["tag_name"]=="hall-v1.01","Latest release did not switch")
    print("Verified main and latest")

if __name__=="__main__":
    main()
