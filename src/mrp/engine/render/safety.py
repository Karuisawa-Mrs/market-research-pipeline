"""Resource and process boundaries for Markdown-to-DOCX rendering.

The Markdown AST is inspected and rewritten before Pandoc sees it: allowed
raster images become self-contained data URIs, active raw content is refused or
removed, and hyperlinks are restricted to harmless web/mail schemes. Pandoc is
then run with its built-in ``--sandbox`` flag, an isolated working directory and
environment, and bounded process output. LibreOffice has no equivalent portable
sandbox; DOCX packages are validated before it is invoked and it runs with an
isolated profile, cwd and environment under time/output limits.
"""

from __future__ import annotations

import base64
import os
import posixpath
import re
import stat
import subprocess
import tempfile
import threading
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from mrp.domain.errors import ErrorCode, MrpError
from mrp.domain.exit_codes import ExitCode

MAX_MARKDOWN_BYTES = 4 * 1024 * 1024
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_IMAGE_BYTES = 32 * 1024 * 1024
MAX_IMAGES = 200
MAX_AST_JSON_BYTES = 64 * 1024 * 1024
MAX_PANDOC_DIAGNOSTIC_BYTES = 1024 * 1024
MAX_DOCX_BYTES = 128 * 1024 * 1024
MAX_DOCX_UNCOMPRESSED_BYTES = 192 * 1024 * 1024
MAX_DOCX_ENTRIES = 4096

_IMAGE_FORMATS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".webp": "image/webp",
}
_IMAGE_SIGNATURES: tuple[tuple[str, tuple[bytes, ...]], ...] = (
    ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ("image/jpeg", (b"\xff\xd8\xff",)),
    ("image/gif", (b"GIF87a", b"GIF89a")),
    ("image/bmp", (b"BM",)),
    ("image/tiff", (b"II*\x00", b"MM\x00*")),
)
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_ALLOWED_LINK_SCHEMES = frozenset({"http", "https", "mailto"})
_DANGEROUS_CSS_RE = re.compile(
    r"url\s*\(|@import|expression\s*\(|image-set\s*\(|javascript\s*:|vbscript\s*:|"
    r"behavior\s*:|-moz-binding|binding\s*:",
    re.IGNORECASE,
)
_RESOURCE_ATTRIBUTES = frozenset(
    {
        "src",
        "srcset",
        "lowsrc",
        "dynsrc",
        "poster",
        "data",
        "href",
        "xlink:href",
        "background",
        "action",
        "formaction",
        "codebase",
        "archive",
        "classid",
        "cite",
        "longdesc",
        "manifest",
        "profile",
        "usemap",
        "ping",
        "srcdoc",
        "imagesrcset",
        "imagesizes",
    }
)
_DANGEROUS_HTML_TAGS = frozenset(
    {
        "img",
        "picture",
        "source",
        "video",
        "audio",
        "track",
        "iframe",
        "frame",
        "frameset",
        "embed",
        "object",
        "applet",
        "param",
        "link",
        "script",
        "style",
        "svg",
        "math",
        "image",
        "use",
        "feimage",
        "foreignobject",
        "meta",
        "base",
        "form",
        "input",
        "button",
        "textarea",
        "select",
        "option",
        "optgroup",
        "body",
        "html",
        "head",
        "marquee",
        "portal",
        "template",
    }
)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_ZIP_ACTIVE_PREFIXES = (
    "word/embeddings/",
    "word/activex/",
    "word/vbadata.xml",
    "word/vbaproject.bin",
)
_ZIP_ACTIVE_REL_TYPES = frozenset(
    {
        "attachedtemplate",
        "afchunk",
        "control",
        "externallink",
        "oleobject",
        "package",
        "subdocument",
    }
)
_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


class OutputLimitExceeded(RuntimeError):
    """A child process exceeded the captured stdout/stderr byte limit."""

    def __init__(self, stream: str, limit: int) -> None:
        super().__init__(f"{stream} exceeded {limit} bytes")
        self.stream = stream
        self.limit = limit


def _render_failure(
    object_name: str | Path,
    reason: str,
    *,
    fix: list[str] | None = None,
    details: dict[str, Any] | None = None,
) -> MrpError:
    return MrpError(
        ErrorCode.RENDER_VALIDATION_FAILED,
        object=str(object_name),
        reason=reason,
        fix=fix
        or [
            "仅使用项目目录内允许的本地栅格图片（PNG/JPEG/GIF/BMP/TIFF/WEBP）",
            "删除原始 HTML/OpenXML 等主动内容，改用标准 Markdown 或 $...$ 数学公式后重试",
        ],
        details=details or {},
        exit_code=ExitCode.EXECUTION_FAILED,
    )


def _preview(value: str, limit: int = 120) -> str:
    text = " ".join(value.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def ensure_markdown_size(text: str, object_name: str | Path) -> None:
    """Reject a source whose UTF-8 representation exceeds the renderer limit."""

    size = len(text.encode("utf-8"))
    if size > MAX_MARKDOWN_BYTES:
        raise _render_failure(
            object_name,
            f"文档源超过资源上限：{size} 字节，上限为 {MAX_MARKDOWN_BYTES} 字节",
            details={"bytes": size, "limit": MAX_MARKDOWN_BYTES},
        )


# ---------------------------------------------------------------------------
# Bounded child processes and isolated environments


def _pump_stream(
    stream: Any,
    cap: int,
    holder: dict[str, Any],
    name: str,
    process: subprocess.Popen[bytes],
) -> None:
    chunks: list[bytes] = []
    retained = 0
    total = 0
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if retained < cap:
                piece = chunk[: cap - retained]
                chunks.append(piece)
                retained += len(piece)
            if total > cap and name not in holder["exceeded"]:
                holder["exceeded"].append(name)
                try:
                    process.kill()
                except OSError:
                    pass
    finally:
        holder[name] = b"".join(chunks)
        try:
            stream.close()
        except OSError:
            pass


def run_bounded_process(
    command: Sequence[str],
    *,
    input_text: str | None = None,
    timeout: float,
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    max_stdout: int,
    max_stderr: int,
) -> subprocess.CompletedProcess[str]:
    """Run a child with bounded captured output and an explicit timeout.

    ``stdout`` and ``stderr`` are drained concurrently into capped buffers; a
    child that writes more than its cap is terminated and reported.
    """

    args = [str(item) for item in command]
    holder: dict[str, Any] = {"exceeded": []}
    with tempfile.TemporaryFile() as stdin_file:
        if input_text is not None:
            stdin_file.write(input_text.encode("utf-8"))
            stdin_file.seek(0)
        process = subprocess.Popen(
            args,
            stdin=stdin_file,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(cwd) if cwd is not None else None,
            env=env,
            shell=False,
        )
        assert process.stdout is not None and process.stderr is not None
        readers = [
            threading.Thread(
                target=_pump_stream,
                args=(process.stdout, max_stdout, holder, "stdout", process),
                daemon=True,
            ),
            threading.Thread(
                target=_pump_stream,
                args=(process.stderr, max_stderr, holder, "stderr", process),
                daemon=True,
            ),
        ]
        for reader in readers:
            reader.start()
        timed_out = False
        try:
            returncode = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            returncode = -1
        for reader in readers:
            reader.join(timeout=5)
        if timed_out:
            raise subprocess.TimeoutExpired(args, timeout)
        if holder["exceeded"]:
            stream_name = str(holder["exceeded"][0])
            limit = max_stdout if stream_name == "stdout" else max_stderr
            raise OutputLimitExceeded(stream_name, limit)
        return subprocess.CompletedProcess(
            args,
            returncode,
            holder.get("stdout", b"").decode("utf-8", errors="replace"),
            holder.get("stderr", b"").decode("utf-8", errors="replace"),
        )


_BASE_ENV_KEYS = frozenset(
    {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "SYSTEMDRIVE",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "COMMONPROGRAMFILES",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "OS",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TZ",
        "LD_LIBRARY_PATH",
        "FONTCONFIG_PATH",
        "FONTCONFIG_FILE",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XAUTHORITY",
    }
)


def _set_env(env: dict[str, str], name: str, value: str) -> None:
    for existing in [key for key in env if key.upper() == name.upper()]:
        env.pop(existing, None)
    env[name] = value


def isolated_environment(workdir: Path, *, extra_keys: Iterable[str] = ()) -> dict[str, str]:
    """Return a stripped environment whose home/temp paths point at ``workdir``."""

    allowed = _BASE_ENV_KEYS | {key.upper() for key in extra_keys}
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in allowed
    }
    home = workdir / "home"
    temp = workdir / "tmp"
    home.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)
    _set_env(env, "HOME", str(home))
    _set_env(env, "USERPROFILE", str(home))
    _set_env(env, "TMPDIR", str(temp))
    _set_env(env, "TEMP", str(temp))
    _set_env(env, "TMP", str(temp))
    _set_env(env, "XDG_CONFIG_HOME", str(home / ".config"))
    _set_env(env, "XDG_CACHE_HOME", str(home / ".cache"))
    _set_env(env, "XDG_DATA_HOME", str(home / ".local" / "share"))
    return env


# ---------------------------------------------------------------------------
# Markdown AST validation and rewriting


class _RawHTMLInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.violations: list[str] = []

    def _flag(self, message: str) -> None:
        if len(self.violations) < 20:
            self.violations.append(message)

    def _inspect_tag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered in _DANGEROUS_HTML_TAGS:
            self._flag(f"<{lowered}>")
        for raw_name, value in attrs:
            name = raw_name.lower()
            if name.startswith("on"):
                self._flag(f"<{lowered} {name}=...>")
            elif name in _RESOURCE_ATTRIBUTES:
                self._flag(f"<{lowered} {name}=...>")
            elif name == "style" and _DANGEROUS_CSS_RE.search(value or ""):
                self._flag(f"<{lowered} style=...>")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._inspect_tag(tag, attrs)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._inspect_tag(tag, attrs)

    def handle_decl(self, decl: str) -> None:
        self._flag(f"<!{decl.split()[0] if decl.split() else 'declaration'}>")

    def handle_pi(self, data: str) -> None:
        self._flag("<?...?>")


def _inspect_raw_html(content: str, object_name: str | Path) -> None:
    stripped = _HTML_COMMENT_RE.sub("", content).strip()
    if not stripped:
        return
    inspector = _RawHTMLInspector()
    try:
        inspector.feed(content)
        inspector.close()
    except Exception as exc:  # pragma: no cover - defensive parser boundary
        raise _render_failure(
            object_name,
            f"无法安全解析原始 HTML：{_preview(content)}（{exc}）",
            details={"raw_html": content[:500]},
        ) from exc
    if inspector.violations:
        raise _render_failure(
            object_name,
            "文档源包含可加载外部或本地资源的原始 HTML："
            + _preview(content)
            + "（触发项：" + "、".join(inspector.violations[:5]) + "）",
            details={"raw_html": content[:500], "violations": inspector.violations[:20]},
        )


def _check_attr(attr: Any, object_name: str | Path, kind: str) -> None:
    if not isinstance(attr, list) or len(attr) < 3 or not isinstance(attr[2], list):
        return
    for pair in attr[2]:
        if not isinstance(pair, list) or len(pair) != 2:
            continue
        key, value = str(pair[0]).lower(), str(pair[1])
        if key.startswith("on") or key in _RESOURCE_ATTRIBUTES:
            raise _render_failure(
                object_name,
                f"{kind} 属性不允许携带可加载资源或执行脚本的设置：{key}",
                details={"attribute": key, "value": value[:300]},
            )
        if key == "style" and _DANGEROUS_CSS_RE.search(value):
            raise _render_failure(
                object_name,
                f"{kind} 的 style 属性包含可加载资源的 CSS：{_preview(value)}",
                details={"attribute": key, "value": value[:300]},
            )


def _check_raw_node(node: dict[str, Any], object_name: str | Path) -> None:
    content = node.get("c")
    if not isinstance(content, list) or len(content) < 2:
        raise _render_failure(object_name, "文档源包含无法识别的原始内容块")
    fmt = str(content[0]).lower()
    body = str(content[1])
    if fmt in {"html", "html4", "html5"}:
        _inspect_raw_html(body, object_name)
        return
    if fmt in {"tex", "latex"}:
        raise _render_failure(
            object_name,
            "文档源包含无法安全转换的原始 TeX 块：" + _preview(body),
            fix=[
                "删除 raw TeX（如 ```{=latex}）块，改用 Pandoc Markdown 或 $...$ / $$...$$ 数学公式",
                "重新运行 render",
            ],
            details={"raw_tex": body[:500]},
        )
    raise _render_failure(
        object_name,
        f"文档源包含无法安全转换的原始内容块（格式：{fmt}）：" + _preview(body),
        details={"format": fmt, "raw": body[:500]},
    )


def assert_safe_raw_nodes(document: Any, object_name: str | Path) -> None:
    """Reject active raw blocks/inlines without touching image resolution."""

    if isinstance(document, dict):
        if document.get("t") in {"RawInline", "RawBlock"}:
            _check_raw_node(document, object_name)
        for value in document.values():
            assert_safe_raw_nodes(value, object_name)
    elif isinstance(document, list):
        for value in document:
            assert_safe_raw_nodes(value, object_name)


def _safe_hyperlink_target(target: str, object_name: str | Path) -> None:
    stripped = target.strip()
    if not stripped or stripped != target:
        raise _render_failure(
            object_name,
            "文档源包含空链接或带首尾空白的链接：" + _preview(target),
            details={"link": target[:300]},
        )
    if stripped.startswith("#"):
        return
    if any(ord(char) < 0x20 for char in stripped):
        raise _render_failure(object_name, "文档源链接包含控制字符", details={"link": target[:300]})
    if _SCHEME_RE.match(stripped):
        parsed = urlsplit(stripped)
        scheme = parsed.scheme.lower()
        if scheme not in _ALLOWED_LINK_SCHEMES:
            raise _render_failure(
                object_name,
                f"文档源包含不支持的链接协议 {scheme!r}：{_preview(stripped)}",
                details={"link": target[:300], "scheme": scheme},
            )
        if scheme in {"http", "https"} and not parsed.netloc:
            raise _render_failure(
                object_name,
                f"文档源包含缺少主机的链接：{_preview(stripped)}",
                details={"link": target[:300]},
            )
        if scheme == "mailto" and not parsed.path:
            raise _render_failure(
                object_name,
                f"文档源包含空的 mailto 链接：{_preview(stripped)}",
                details={"link": target[:300]},
            )
        return
    raise _render_failure(
        object_name,
        "文档源包含相对或本地文件链接（仅允许 http/https/mailto 与 #锚点）：" + _preview(stripped),
        details={"link": target[:300]},
    )


def _resolved_roots(source: Path, allowed_roots: Sequence[Path] | None) -> list[Path]:
    roots_input = list(allowed_roots) if allowed_roots is not None else [source.resolve().parent]
    roots: list[Path] = []
    for root in roots_input:
        try:
            resolved = Path(root).expanduser().resolve(strict=True)
        except OSError:
            continue
        if resolved.is_dir() and resolved not in roots:
            roots.append(resolved)
    if not roots:
        raise _render_failure(source, "没有可用的本地资源根目录，无法验证文档引用的图片")
    return roots


def _image_mime(data: bytes, suffix: str) -> str | None:
    expected = _IMAGE_FORMATS.get(suffix.lower())
    if expected is None:
        return None
    if expected == "image/webp":
        return expected if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None
    for mime, signatures in _IMAGE_SIGNATURES:
        if mime == expected and any(data.startswith(signature) for signature in signatures):
            return mime
    return None


@dataclass
class _AstContext:
    source: Path
    roots: list[Path]
    images: list[Path]
    total_image_bytes: int = 0
    image_occurrences: int = 0


def _resolve_image_target(raw_target: str, ctx: _AstContext) -> Path:
    target = raw_target.strip()
    if not target:
        raise _render_failure(ctx.source, "文档源包含空的图片引用")
    if target != raw_target or any(ord(char) < 0x20 for char in target):
        raise _render_failure(
            ctx.source,
            "文档源图片路径包含首尾空白或控制字符：" + _preview(raw_target),
            details={"image": raw_target[:300]},
        )
    if target.startswith(("\\\\", "//")):
        raise _render_failure(
            ctx.source,
            "文档源引用的图片路径超出项目目录与文档源目录（禁止 UNC/网络路径）：" + _preview(target),
            details={"image": target[:300]},
        )
    is_windows_drive = len(target) >= 2 and target[1] == ":" and target[0].isalpha()
    if _SCHEME_RE.match(target) and not is_windows_drive:
        scheme = target.split(":", 1)[0].lower()
        if scheme in {"http", "https", "ftp", "ftps", "data", "file", "javascript", "mailto"}:
            raise _render_failure(
                ctx.source,
                "文档源引用的图片使用不允许的远程或非本地协议："
                + _preview(target),
                fix=["将图片下载到项目目录并使用允许根目录内的相对路径引用；不接受 data:/file:/远程 URL"],
                details={"image": target[:300], "scheme": scheme},
            )
        raise _render_failure(
            ctx.source,
            "文档源引用的图片使用不允许的远程或非本地协议："
            + _preview(target),
            details={"image": target[:300], "scheme": scheme},
        )
    decoded = unquote(target)
    if "\x00" in decoded:
        raise _render_failure(ctx.source, "文档源图片路径包含空字节", details={"image": target[:300]})
    if "?" in decoded or "#" in decoded:
        raise _render_failure(
            ctx.source,
            "本地图片路径不允许包含查询串或片段：" + _preview(target),
            details={"image": target[:300]},
        )
    raw_path = Path(decoded)
    if not raw_path.is_absolute():
        raw_path = ctx.source.resolve().parent / raw_path
    candidate = raw_path.resolve(strict=False)
    if not any(candidate.is_relative_to(root) for root in ctx.roots):
        raise _render_failure(
            ctx.source,
            "文档源引用的图片路径超出项目目录与文档源目录：" + _preview(target),
            fix=["将图片放入项目目录，并使用项目内相对路径引用"],
            details={"image": target[:300], "resolved": str(candidate)},
        )
    if not candidate.is_file():
        raise _render_failure(
            ctx.source,
            "文档源引用的图片不存在：" + _preview(target),
            fix=["修正图片相对路径，或将图片放入项目目录后重试"],
            details={"image": target[:300], "resolved": str(candidate)},
        )
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise _render_failure(
            ctx.source,
            "无法解析文档源引用的图片：" + _preview(target),
            details={"image": target[:300], "error": str(exc)},
        ) from exc
    if not any(resolved.is_relative_to(root) for root in ctx.roots):
        raise _render_failure(
            ctx.source,
            "文档源引用的图片经符号链接解析后超出项目目录与文档源目录：" + _preview(target),
            details={"image": target[:300], "resolved": str(resolved)},
        )
    if resolved.suffix.lower() not in _IMAGE_FORMATS:
        raise _render_failure(
            ctx.source,
            "文档源引用的图片不是允许的本地栅格图片格式：" + _preview(target),
            fix=["仅支持 PNG/JPEG/GIF/BMP/TIFF/WEBP 栅格图片；不支持 SVG 或任意文件"],
            details={"image": target[:300], "suffix": resolved.suffix},
        )
    return resolved


def _embedded_image(raw_target: str, ctx: _AstContext) -> str:
    if ctx.image_occurrences >= MAX_IMAGES:
        raise _render_failure(
            ctx.source,
            f"文档源图片数量超过资源上限：最多 {MAX_IMAGES} 张",
            details={"limit": MAX_IMAGES},
        )
    ctx.image_occurrences += 1
    resolved = _resolve_image_target(raw_target, ctx)
    try:
        size = resolved.stat().st_size
        if size > MAX_IMAGE_BYTES:
            raise _render_failure(
                ctx.source,
                f"文档源引用的图片超过单个文件上限：{resolved.name}（{size} 字节，上限 {MAX_IMAGE_BYTES} 字节）",
                details={"image": raw_target[:300], "bytes": size, "limit": MAX_IMAGE_BYTES},
            )
        with resolved.open("rb") as handle:
            data = handle.read(MAX_IMAGE_BYTES + 1)
    except MrpError:
        raise
    except OSError as exc:
        raise _render_failure(
            ctx.source,
            "无法读取文档源引用的图片：" + _preview(raw_target),
            details={"image": raw_target[:300], "error": str(exc)},
        ) from exc
    if len(data) > MAX_IMAGE_BYTES:
        raise _render_failure(
            ctx.source,
            f"文档源引用的图片超过单个文件上限：{resolved.name}（上限 {MAX_IMAGE_BYTES} 字节）",
            details={"image": raw_target[:300], "limit": MAX_IMAGE_BYTES},
        )
    if ctx.total_image_bytes + len(data) > MAX_TOTAL_IMAGE_BYTES:
        raise _render_failure(
            ctx.source,
            f"文档源图片总大小超过资源上限：{MAX_TOTAL_IMAGE_BYTES} 字节",
            details={"limit": MAX_TOTAL_IMAGE_BYTES},
        )
    mime = _image_mime(data, resolved.suffix)
    if mime is None:
        raise _render_failure(
            ctx.source,
            "文档源引用的图片内容与扩展名不符或不是受支持的栅格图片：" + _preview(raw_target),
            details={"image": raw_target[:300], "suffix": resolved.suffix},
        )
    ctx.total_image_bytes += len(data)
    if resolved not in ctx.images:
        ctx.images.append(resolved)
    return "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")


_DROP = object()


def _sanitize_node(node: Any, ctx: _AstContext) -> Any:
    if isinstance(node, dict):
        node_type = node.get("t")
        if node_type in {"RawInline", "RawBlock"}:
            _check_raw_node(node, ctx.source)
            return _DROP
        content = node.get("c")
        if node_type == "Image" and isinstance(content, list) and len(content) == 3:
            target = content[2]
            if not isinstance(target, list) or len(target) < 1:
                raise _render_failure(ctx.source, "文档源包含无法识别的图片节点")
            _check_attr(content[0], ctx.source, "图片")
            raw_target = str(target[0])
            target[0] = _embedded_image(raw_target, ctx)
            content[1] = _sanitize_node(content[1], ctx)
            return node
        if node_type == "Link" and isinstance(content, list) and len(content) == 3:
            target = content[2]
            if not isinstance(target, list) or len(target) < 1:
                raise _render_failure(ctx.source, "文档源包含无法识别的链接节点")
            _check_attr(content[0], ctx.source, "链接")
            raw_target = str(target[0])
            _safe_hyperlink_target(raw_target, ctx.source)
            content[1] = _sanitize_node(content[1], ctx)
            return node
        if node_type in {"Div", "Span"} and isinstance(content, list) and len(content) >= 2:
            _check_attr(content[0], ctx.source, "原始 HTML 容器")
            if isinstance(content[0], list) and len(content[0]) >= 3:
                content[0][2] = []
            content[1] = _sanitize_node(content[1], ctx)
            return node
        if node_type in {"CodeBlock", "Code"} and isinstance(content, list) and len(content) >= 2:
            _check_attr(content[0], ctx.source, node_type)
            return node
        if node_type == "Header" and isinstance(content, list) and len(content) >= 3:
            _check_attr(content[1], ctx.source, "标题")
            content[2] = _sanitize_node(content[2], ctx)
            return node
        if isinstance(content, list):
            node["c"] = _sanitize_node(content, ctx)
            return node
        return {
            key: _sanitize_node(value, ctx)
            for key, value in node.items()
        }
    if isinstance(node, list):
        result: list[Any] = []
        for item in node:
            value = _sanitize_node(item, ctx)
            if value is not _DROP:
                result.append(value)
        return result
    return node


def sanitize_markdown_ast(
    document: Any,
    *,
    source: Path,
    allowed_roots: Sequence[Path] | None,
) -> list[Path]:
    """Validate/sanitize a Pandoc JSON AST in place and return distinct local images."""

    if not isinstance(document, dict) or not isinstance(document.get("blocks"), list):
        raise _render_failure(source, "Pandoc 未返回合法的 AST JSON，无法检查文档资源")
    ctx = _AstContext(source=Path(source), roots=_resolved_roots(Path(source), allowed_roots), images=[])
    document["blocks"] = _sanitize_node(document["blocks"], ctx)
    document["meta"] = {}
    return ctx.images


# ---------------------------------------------------------------------------
# DOCX package and relationship inspection


def zip_package_violations(archive: zipfile.ZipFile, names: Iterable[str]) -> list[str]:
    """Return package-size, entry-name and active-content violations."""

    violations: list[str] = []
    infos = archive.infolist()
    if len(infos) > MAX_DOCX_ENTRIES:
        violations.append(f"ZIP 条目数超过上限：{len(infos)} > {MAX_DOCX_ENTRIES}")
    total = 0
    for info in infos:
        entry = info.filename
        total += max(0, int(info.file_size))
        if entry.startswith(("/", "\\")) or "\\" in entry or re.match(r"^[A-Za-z]:", entry):
            violations.append(f"ZIP 条目使用绝对或非规范路径：{entry[:160]}")
        if any(part == ".." for part in entry.split("/")):
            violations.append(f"ZIP 条目包含路径穿越：{entry[:160]}")
        if stat.S_ISLNK(info.external_attr >> 16):
            violations.append(f"ZIP 条目为符号链接：{entry[:160]}")
        lowered = entry.lower()
        if lowered.startswith(_ZIP_ACTIVE_PREFIXES):
            violations.append(f"DOCX 包含不允许的活动内容部件：{entry[:160]}")
    if total > MAX_DOCX_UNCOMPRESSED_BYTES:
        violations.append(f"DOCX 解压总大小超过上限：{total} > {MAX_DOCX_UNCOMPRESSED_BYTES} 字节")
    return violations


def _internal_target_ok(owner_dir: str, target: str) -> str | None:
    if not target or _SCHEME_RE.match(target) or target.startswith(("/", "\\", "//")):
        return None
    path_part = target.split("#", 1)[0].split("?", 1)[0]
    if "\\" in path_part:
        return None
    normalized = posixpath.normpath(posixpath.join(owner_dir, path_part)) if owner_dir else posixpath.normpath(path_part)
    if normalized == ".." or normalized.startswith("../") or normalized.startswith("/"):
        return None
    return normalized


def _safe_external_hyperlink(target: str) -> bool:
    if not target or target != target.strip() or any(ord(ch) < 0x20 for ch in target):
        return False
    parsed = urlsplit(target)
    scheme = parsed.scheme.lower()
    if scheme in {"http", "https"}:
        return bool(parsed.netloc)
    if scheme == "mailto":
        return bool(parsed.path)
    return False


def docx_relationship_violations(archive: zipfile.ZipFile, names: Iterable[str]) -> list[str]:
    """Check external relationships and embedded image references in a DOCX."""

    name_set = set(names)
    violations: list[str] = []
    rels_by_part: dict[str, dict[str, tuple[str, str, str]]] = {}
    for rel_name in sorted(name_set):
        if not rel_name.lower().endswith(".rels") or "/_rels/" not in "/" + rel_name:
            continue
        try:
            if archive.getinfo(rel_name).file_size > MAX_AST_JSON_BYTES:
                violations.append(f"关系部件过大：{rel_name}")
                continue
            root = ET.fromstring(archive.read(rel_name))
        except (ET.ParseError, KeyError, OSError, zipfile.BadZipFile) as exc:
            violations.append(f"关系部件无法解析：{rel_name}（{exc}）")
            continue
        rels_dir = posixpath.dirname(rel_name)
        owner_dir = posixpath.dirname(rels_dir) if posixpath.basename(rels_dir) == "_rels" else ""
        owner_base = posixpath.basename(rel_name)[: -len(".rels")]
        owner_part = posixpath.join(owner_dir, owner_base) if owner_dir else owner_base
        part_rels: dict[str, tuple[str, str, str]] = {}
        relationship_elements = [
            element for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "Relationship"
        ]
        if not relationship_elements:
            violations.append(f"关系部件缺少 Relationship 元素：{rel_name}")
        for element in relationship_elements:
            rel_id = element.get("Id") or ""
            rel_type = element.get("Type") or ""
            target = element.get("Target") or ""
            mode = element.get("TargetMode") or ""
            type_name = rel_type.rsplit("/", 1)[-1].lower()
            if not rel_id:
                violations.append(f"{rel_name} 存在空关系 Id")
                continue
            if mode.lower() == "external":
                if type_name == "hyperlink":
                    if not _safe_external_hyperlink(target):
                        violations.append(f"{rel_name} 外部超链接目标不受允许：{target[:200]!r}")
                else:
                    violations.append(f"{rel_name} 含外部关系（{type_name or 'unknown'}）：{target[:200]!r}")
            elif mode:
                violations.append(f"{rel_name} 关系 {rel_id} 使用未知 TargetMode：{mode!r}")
            else:
                if type_name in _ZIP_ACTIVE_REL_TYPES:
                    violations.append(f"{rel_name} 含活动关系类型：{type_name} -> {target[:200]!r}")
                normalized = _internal_target_ok(owner_dir, target)
                if normalized is None:
                    violations.append(f"{rel_name} 内部关系目标越界或非规范：{target[:200]!r}")
                elif type_name == "image":
                    if not normalized.startswith("word/media/") or normalized not in name_set:
                        violations.append(f"{rel_name} 图片关系未指向包内 word/media 部件：{target[:200]!r}")
            part_rels[rel_id] = (rel_type, target, mode)
        rels_by_part[owner_part] = part_rels

    image_attr_names = {"embed", "link", "id", "relid", "src", "href"}
    for part_name in sorted(name_set):
        lowered = part_name.lower()
        if not lowered.endswith(".xml") or lowered.endswith(".rels") or lowered.startswith("docprops/"):
            continue
        try:
            size = archive.getinfo(part_name).file_size
            if size > MAX_AST_JSON_BYTES:
                violations.append(f"XML 部件过大：{part_name}")
                continue
            raw = archive.read(part_name)
        except (KeyError, OSError, zipfile.BadZipFile):
            continue
        try:
            xml_root = ET.fromstring(raw)
        except ET.ParseError:
            continue
        part_rels = rels_by_part.get(part_name, {})
        for element in xml_root.iter():
            tag = element.tag.rsplit("}", 1)[-1]
            if tag in {"altChunk", "OLEObject"}:
                violations.append(f"{part_name} 包含活动嵌入元素：{tag}")
                continue
            if tag not in {"blip", "imagedata"}:
                continue
            for raw_key, value in element.attrib.items():
                key = raw_key.rsplit("}", 1)[-1].lower()
                if key not in image_attr_names or not value:
                    continue
                if key in {"link", "src", "href"}:
                    violations.append(f"{part_name} 图片使用外部链接或源属性：{value[:160]}")
                    continue
                if value not in part_rels:
                    violations.append(f"{part_name} 图片引用缺少关系：{value[:160]}")
                    continue
                rel_type, target, mode = part_rels[value]
                type_name = rel_type.rsplit("/", 1)[-1].lower()
                normalized = _internal_target_ok(posixpath.dirname(part_name), target)
                if (
                    type_name != "image"
                    or mode.lower() == "external"
                    or normalized is None
                    or not normalized.startswith("word/media/")
                    or normalized not in name_set
                ):
                    violations.append(f"{part_name} 图片关系不安全：{value[:80]} -> {target[:160]}")
    return violations
