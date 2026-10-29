#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 DEBUG 日志里解析「Mooncake register kv caches metadata」那一行，
对比 P / D 两侧的
  * kv_group2layeridx  : 每个缓存组 → (group_spec, layer_indices)
  * kv_caches_base_addr: 每层 → 注册的地址列表（**长度就是关键**）

被测假设：D 侧报 "not enough values to unpack (expected 2, got 1)"，
说明某层只有 1 个地址。要定位是「谁的那一层」。
"""
import ast
import re
import sys

MARK = "Mooncake register kv caches metadata:"


def balanced(s, start, open_ch="[", close_ch="]"):
    """从 s[start] == open_ch 开始，返回配对的整段文本。"""
    assert s[start] == open_ch, s[start:start + 5]
    depth = 0
    in_str = False
    quote = ""
    i = start
    while i < len(s):
        c = s[i]
        if in_str:
            if c == "\\":
                i += 2
                continue
            if c == quote:
                in_str = False
        else:
            if c in "\"'":
                in_str = True
                quote = c
            elif c == open_ch:
                depth += 1
            elif c == close_ch:
                depth -= 1
                if depth == 0:
                    return s[start:i + 1]
        i += 1
    raise ValueError("unbalanced")


def extract_field(line, name):
    key = name + "="
    i = line.find(key)
    if i < 0:
        return None
    j = i + len(key)
    # 括号类型按首字符判定（dict 用 {}，list 用 []）
    if line[j] == "[":
        return balanced(line, j, "[", "]")
    if line[j] == "{":
        return balanced(line, j, "{", "}")
    raise ValueError(f"{name} 的值既不是 list 也不是 dict: {line[j:j+8]!r}")


def analyze(path, label):
    txt = open(path, encoding="utf-8", errors="ignore").read()
    # 每行可能被 worker 前缀包裹；按 MARK 逐条处理
    lines = [ln for ln in txt.splitlines() if MARK in ln]
    print(f"########## {label}  ({len(lines)} 条 metadata 行) ##########")
    if not lines:
        print("  <没有 metadata 行>")
        return
    # 取第一条（同一节点各 TP worker 结构应一致）
    ln = lines[0]
    print("  来源行 worker 前缀:", ln[:ln.find("DEBUG") if "DEBUG" in ln else 40].strip())

    g2l_s = extract_field(ln, "kv_group2layeridx")
    base_s = extract_field(ln, "kv_caches_base_addr")
    g2l = ast.literal_eval(g2l_s)
    base = ast.literal_eval(base_s)

    print(f"  层数（kv_caches_base_addr 长度）: {len(base)}")
    counts = [len(x) for x in base]
    from collections import Counter
    print(f"  每层地址数的分布: {dict(Counter(counts))}")
    print()
    print("  组表（组号: spec 类型, layer 索引 -> 该层地址数）:")
    for gid, (spec, idxs) in sorted(g2l.items(), key=lambda kv: int(kv[0])):
        stype = spec.get("kv_cache_spec_type")
        names = spec.get("layer_names") or []
        detail = ", ".join(
            f"{i}:{len(base[i]) if i < len(base) else 'OOR'}" for i in idxs
        )
        flag = "  <<<< MambaSpec" if stype == "MambaSpec" else ""
        print(f"    组{gid}: {stype}  n_layers={len(idxs)}{flag}")
        print(f"         层->地址数 [{detail}]")
        if names:
            print(f"         层名: {names[:4]}{' ...' if len(names) > 4 else ''}")
    print()
    # 明确列出所有地址数 != 2 的层
    odd = [(i, len(x)) for i, x in enumerate(base) if len(x) != 2]
    print(f"  ★ 地址数 != 2 的层: {odd if odd else '无（所有层都是 2）'}")


if __name__ == "__main__":
    for p, lab in zip(sys.argv[1::2], sys.argv[2::2]):
        analyze(p, lab)
        print()
