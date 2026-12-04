#!/usr/bin/env python3
"""Derive a provisional API list for resdep-extract from the cFE/OSAL headers.

This is not the API model (model/<version>/*.yaml). It only lets the
extractor be exercised on the whole target before the model exists. Roles are
assigned from the prototypes by the rules in role_of(); the output keeps the
prototype text so that every role can be checked against the header.

usage: make_apis_provisional.py --cfs-dir <bundle root> --out <apis.json>
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

HEADER_GLOBS = ("cfe/modules/core_api/fsw/inc/*.h", "osal/src/os/inc/*.h")

# Which functions are taken (resource-related API families).
WANT = re.compile(
    r"^(CFE_TBL_(Register|Share|Unregister|Load|Update|Validate|Manage|GetAddress|GetAddresses|"
    r"ReleaseAddress|ReleaseAddresses|GetStatus|GetInfo|DumpToBuffer|Modified|NotifyByMessage)"
    r"|CFE_SB_(CreatePipe|DeletePipe|GetPipeIdByName|GetPipeName|Subscribe|SubscribeEx|SubscribeLocal|"
    r"Unsubscribe|UnsubscribeLocal|TransmitMsg|TransmitBuffer|ReceiveBuffer)"
    r"|CFE_MSG_Init"
    r"|CFE_ES_\w+ByName|CFE_ES_CreateChildTask|CFE_ES_DeleteChildTask"
    r"|CFE_ES_RegisterCDS|CFE_ES_CopyToCDS|CFE_ES_RestoreFromCDS"
    r"|OS_\w+Create|OS_\w+GetIdByName|OS_TimerAdd|OS_\w+Delete)$"
)

PROTO = re.compile(
    r"^(?:[A-Za-z_][A-Za-z_0-9 \*]*?)\b((?:CFE|OS)_[A-Za-z0-9_]+)\s*\(([^;{]*)\)\s*;", re.M | re.S
)

FN_TYPES = re.compile(r"(FuncPtr_t|Callback_t|osal_task_entry)\b")
ID_TYPES = re.compile(
    r"\b(CFE_SB_MsgId_t|CFE_SB_PipeId_t|CFE_TBL_Handle_t|CFE_TBL_HandleId_t|CFE_ES_CDSHandle_t|"
    r"CFE_ES_TaskId_t|CFE_ES_AppId_t|osal_id_t)\b"
)
MSG_TYPES = re.compile(r"\b(CFE_MSG_Message_t|CFE_SB_Buffer_t)\b")


def role_of(func: str, ptype: str) -> str:
    """Role of one parameter, from its declared type.

    fn  : function pointer types
    key : names and paths (const char *), IDs and handles passed by value,
          arrays of handles; message buffers passed by single pointer are
          "key:location" (the buffer address is the key, as `via: location`
          in the model)
    out : pointers to non-const objects (the API writes through them)
    val : everything else
    """
    t = " ".join(ptype.split())
    is_ptr = "*" in t or "[" in t
    if FN_TYPES.search(t) or "(*" in t:
        return "fn"
    if not is_ptr:
        return "key" if ID_TYPES.search(t) else "val"
    if re.match(r"^const char \*", t):
        return "key"
    if MSG_TYPES.search(t) and t.count("*") == 1:
        return "key:location"
    if t.startswith("const "):
        return "key" if ID_TYPES.search(t) else "val"
    if t.startswith("void *") and t.count("*") == 1 and func == "OS_TimerAdd":
        return "val"  # callback_arg: handed to the callback, not written
    return "out"


def split_params(text: str) -> list[str]:
    text = " ".join(text.split())
    if text in ("", "void"):
        return []
    return [p.strip() for p in text.split(",")]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cfs-dir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    apis = {}
    for pattern in HEADER_GLOBS:
        for h in sorted(glob.glob(os.path.join(a.cfs_dir, pattern))):
            src = open(h, errors="replace").read()
            src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
            src = re.sub(r"^\s*#.*$", "", src, flags=re.M)
            for m in PROTO.finditer(src):
                name = m.group(1)
                if not WANT.match(name) or name in apis:
                    continue
                params = split_params(m.group(2))
                args = []
                for i, p in enumerate(params):
                    ptype = re.sub(r"\b[A-Za-z_][A-Za-z_0-9]*(\[\])?$", lambda mm: mm.group(1) or "", p).strip()
                    role, _, via = role_of(name, ptype).partition(":")
                    arg = {"index": i, "role": role}
                    if via:
                        arg["via"] = via
                    args.append(arg)
                apis[name] = {
                    "args": args,
                    "proto": "(" + ", ".join(params) + ")",
                    "header": os.path.relpath(h, a.cfs_dir),
                }
    out = {k: apis[k] for k in sorted(apis)}
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print(f"{len(out)} APIs written to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
