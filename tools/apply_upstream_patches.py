# -*- coding: utf-8 -*-
"""Apply / revert the desktop-only patches on the pinned upstream mybooks clone.

Patches live in ``installer/patches/*.patch`` and are applied with ``git apply``.
They are intentionally small and reviewable; keeping them here (instead of
editing the upstream clone) makes it obvious what the desktop build changes.

Usage:
  python tools/apply_upstream_patches.py --mybooks <clone>
  python tools/apply_upstream_patches.py --mybooks <clone> --check
  python tools/apply_upstream_patches.py --mybooks <clone> --revert
"""
from __future__ import annotations

import argparse
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PATCH_DIR = os.path.join(REPO, "installer", "patches")


def _patches() -> list[str]:
    return sorted(glob.glob(os.path.join(PATCH_DIR, "*.patch")))


def _git(clone: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", clone, *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


def _is_applied(clone: str, patch: str) -> bool:
    return _git(clone, "apply", "--reverse", "--check", patch).returncode == 0


def _can_apply(clone: str, patch: str) -> tuple[bool, str]:
    proc = _git(clone, "apply", "--check", patch)
    return proc.returncode == 0, proc.stderr.strip()


def apply_patches(clone: str, check_only: bool = False) -> list[str]:
    """Apply every patch that is not applied yet; return newly applied paths."""
    applied: list[str] = []
    for patch in _patches():
        name = os.path.basename(patch)
        if _is_applied(clone, patch):
            print("[patch] already applied: %s" % name)
            continue
        ok, err = _can_apply(clone, patch)
        if not ok:
            if applied and not check_only:
                revert_patches(clone, applied)
            raise SystemExit(
                "补丁无法应用：%s\n%s\n上游代码可能已变化，请更新补丁。" % (name, err))
        if check_only:
            print("[patch] can apply: %s" % name)
            continue
        proc = _git(clone, "apply", "--whitespace=nowarn", patch)
        if proc.returncode != 0:
            if applied:
                revert_patches(clone, applied)
            raise SystemExit("应用补丁失败：%s\n%s" % (name, proc.stderr.strip()))
        print("[patch] applied: %s" % name)
        applied.append(patch)
    return applied


def revert_patches(clone: str, patches: list[str] | None = None) -> None:
    for patch in reversed(patches if patches is not None else _patches()):
        name = os.path.basename(patch)
        if not _is_applied(clone, patch):
            print("[patch] not applied, skip: %s" % name)
            continue
        proc = _git(clone, "apply", "--reverse", "--whitespace=nowarn", patch)
        if proc.returncode != 0:
            raise SystemExit("回滚补丁失败：%s\n%s" % (name, proc.stderr.strip()))
        print("[patch] reverted: %s" % name)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="apply desktop patches to mybooks")
    parser.add_argument("--mybooks", required=True,
                        help="mybooks clone (the pinned upstream checkout)")
    parser.add_argument("--check", action="store_true",
                        help="only verify that every patch can be applied")
    parser.add_argument("--revert", action="store_true",
                        help="reverse the patches instead of applying them")
    parser.add_argument("--list", action="store_true",
                        help="list patch files and exit")
    args = parser.parse_args(argv)

    clone = os.path.abspath(args.mybooks)
    if not os.path.isdir(os.path.join(clone, "webserver")):
        raise SystemExit("mybooks 克隆无效：%s" % clone)
    top = _git(clone, "rev-parse", "--is-inside-work-tree")
    if top.returncode != 0 or top.stdout.strip() != "true":
        raise SystemExit("不是 git 工作树，无法应用补丁：%s" % clone)
    if args.list:
        for patch in _patches():
            print(os.path.basename(patch))
        return 0
    if args.revert:
        revert_patches(clone)
        return 0
    apply_patches(clone, check_only=args.check)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
