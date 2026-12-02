#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0 AND MIT
# 用途：parity 回放用 multipart / 固定 content-type 请求体生成器。
# 用法：python scripts/parity_multipart.py <case.json> <out.body>
#   - case 含 multipart：写出确定性 body（固定 boundary），stdout 打印 content-type；
#   - case 仅含 content_type（无 body 场景，如缺 boundary 的 multipart 头）：写空 body；
#   - 其余 case：退出码 3（调用方回落 JSON body）。
# 不做：不读库、不发请求、不打印任何凭据。
import json
import sys
from pathlib import Path

BOUNDARY = "----fscparity"


def build(case: dict) -> bytes:
    spec = case["multipart"]
    out = bytearray()
    for k, v in (spec.get("fields") or {}).items():
        out.extend(f"--{BOUNDARY}\r\n".encode())
        out.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode())
        out.extend(str(v).encode())
        out.extend(b"\r\n")
    f = spec.get("file")
    if f:
        out.extend(f"--{BOUNDARY}\r\n".encode())
        out.extend(
            (
                f'Content-Disposition: form-data; name="{f.get("field") or "file"}"; '
                f'filename="{f["filename"]}"\r\n'
            ).encode()
        )
        out.extend(f'Content-Type: {f.get("content_type") or "application/octet-stream"}\r\n\r\n'.encode())
        out.extend((f.get("content_text") or "").encode())
        out.extend(b"\r\n")
    out.extend(f"--{BOUNDARY}--\r\n".encode())
    return bytes(out)


def main() -> int:
    case = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = Path(sys.argv[2])
    if case.get("multipart"):
        out.write_bytes(build(case))
        print(f"multipart/form-data; boundary={BOUNDARY}")
        return 0
    if case.get("content_type"):
        out.write_bytes(b"")
        print(case["content_type"])
        return 0
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
