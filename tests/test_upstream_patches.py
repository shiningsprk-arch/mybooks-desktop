# -*- coding: utf-8 -*-
"""上游补丁可应用性回归：pin 变了或上游改了相关代码时尽早失败。"""
import importlib.util
import os

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _find_clone():
    candidates = [
        os.environ.get("MYBOOKS_CLONE"),
        os.path.join(os.path.dirname(REPO), "mybooks源码", "mybooks-latest"),
        os.path.join(REPO, ".upstream", "mybooks"),
    ]
    for clone in candidates:
        if clone and os.path.isdir(os.path.join(clone, "webserver")):
            return clone
    return ""


def test_patches_apply_to_upstream():
    clone = _find_clone()
    if not clone:
        pytest.skip("mybooks clone not found")
    path = os.path.join(REPO, "tools", "apply_upstream_patches.py")
    spec = importlib.util.spec_from_file_location("apply_upstream_patches", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # check_only 只做 git apply --check，不会修改工作树。
    module.apply_patches(clone, check_only=True)
