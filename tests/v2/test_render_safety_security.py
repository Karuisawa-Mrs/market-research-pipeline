"""Security regression tests for Markdown/DOCX rendering with canary resources."""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import threading
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from docx import Document

from mrp.domain.errors import ErrorCode, MrpError
from mrp.engine import commands
from mrp.engine.render import docx as docx_engine
from mrp.engine.render import layout as layout_engine
from mrp.engine.render import pandoc as pandoc_engine
from mrp.engine.render import safety
from tests.v2.engine_helpers import make_project

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
PNG_ALT = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class _CanaryHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server API
        self.server.requests.append(self.path)  # type: ignore[attr-defined]
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.end_headers()
        self.wfile.write(PNG_1X1)

    def log_message(self, format: str, *args: Any) -> None:
        return


@contextmanager
def _canary_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _CanaryHandler)
    server.requests = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _setup(tmp_path: Path, *, image: bool = True) -> tuple[Path, Path, Path]:
    project = make_project(tmp_path / "project", mode="analyze")
    drafts = project / "drafts"
    drafts.mkdir(exist_ok=True)
    if image:
        (drafts / "local.png").write_bytes(PNG_1X1)
    return project, drafts, drafts / "document.md"


def _reason_for_failure(markdown: str, source: Path, roots: list[Path]) -> str:
    with pytest.raises(MrpError) as caught:
        docx_engine.validate_markdown_source(markdown, source, allowed_roots=roots)
    error = caught.value
    assert error.code == ErrorCode.RENDER_VALIDATION_FAILED
    assert error.exit_code == 4
    return error.reason


def _assert_render_rejected(project: Path, source: Path, markdown: str, fragment: str = "") -> None:
    source.write_text(markdown, encoding="utf-8", newline="\n")
    before = (project / "project.json").read_bytes()
    with pytest.raises(MrpError) as caught:
        commands.render_command(project, kind="research-design", input_value=str(source))
    error = caught.value
    assert error.code == ErrorCode.RENDER_VALIDATION_FAILED
    assert error.exit_code == 4
    if fragment:
        assert fragment in error.reason
    assert (project / "project.json").read_bytes() == before
    assert not (project / "deliverables" / "research-design.docx").exists()


def test_inline_reference_and_shortcut_remote_images_rejected_without_network(tmp_path: Path) -> None:
    project, drafts, source = _setup(tmp_path)
    with _canary_server() as server:
        base = f"http://127.0.0.1:{server.server_port}"
        templates = {
            "inline": f"![x]({base}/inline.png)",
            "inline_angle": f"![x](<{base}/inline-angle.png>)",
            "inline_title": f'![x]({base}/inline-title.png "title")',
            "ref_full": f"![x][fig]\n\n[fig]: {base}/ref-full.png",
            "ref_angle": f"![x][fig]\n\n[fig]: <{base}/ref-angle.png> \"title\"",
            "ref_collapsed": f"![fig][]\n\n[fig]: {base}/ref-collapsed.png",
            "ref_shortcut": f"![fig]\n\n[fig]: {base}/ref-shortcut.png",
            "table_cell": f"| 列 |\n| --- |\n| ![x][fig] |\n\n[fig]: {base}/table.png",
            "list_item": f"- ![x][fig]\n\n[fig]: {base}/list.png",
        }
        for name, body in templates.items():
            source.write_text(f"# 远程图片拦截\n\n{body}\n", encoding="utf-8", newline="\n")
            with pytest.raises(MrpError) as caught:
                commands.render_command(project, kind="research-design", input_value=str(source))
            assert caught.value.code == ErrorCode.RENDER_VALIDATION_FAILED, name
            assert caught.value.exit_code == 4, name
            assert "远程" in caught.value.reason or "协议" in caught.value.reason, name
        assert server.requests == []


def test_local_image_traversal_absolute_file_uri_and_format_limits(tmp_path: Path) -> None:
    project, drafts, source = _setup(tmp_path)
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG_ALT)
    roots = [project, drafts]
    disallowed = {
        "relative_outside": "![x](../../outside.png)",
        "percent_encoded_outside": "![x](%2e%2e/%2e%2e/outside.png)",
        "absolute_outside": f"![x]({outside.as_posix()})",
        "file_uri": f"![x]({outside.as_uri()})",
        "unc": "![x](//127.0.0.1/share/outside.png)",
        "data_uri": f"![x](data:image/png;base64,{base64.b64encode(PNG_1X1).decode()})",
    }
    for name, body in disallowed.items():
        reason = _reason_for_failure(f"# 本地越界\n\n{body}\n", source, roots)
        assert "超出项目目录与文档源目录" in reason or "协议" in reason, (name, reason)
    reference_escape = "![x][fig]\n\n[fig]: ../../outside.png\n"
    assert "超出项目目录与文档源目录" in _reason_for_failure(
        f"# 引用越界\n\n{reference_escape}", source, roots
    )
    if os.name == "nt":
        backslash = "![x](..\\..\\outside.png)"
        assert "超出项目目录与文档源目录" in _reason_for_failure(
            f"# 反斜杠越界\n\n{backslash}", source, roots
        )

    svg = drafts / "vector.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><image href="https://canary.invalid/x.png"/></svg>',
        encoding="utf-8",
    )
    assert "不是允许的本地栅格图片格式" in _reason_for_failure(
        "# SVG\n\n![x](vector.svg)\n", source, roots
    )
    fake = drafts / "fake.png"
    fake.write_text("not a png, just canary text", encoding="utf-8")
    assert "内容与扩展名不符" in _reason_for_failure("# 伪图\n\n![x](fake.png)\n", source, roots)
    _assert_render_rejected(
        project, source, "# 越界端到端\n\n![x](../../outside.png)\n", "超出项目目录与文档源目录"
    )


def test_raw_html_and_active_raw_blocks_cannot_fetch_resources(tmp_path: Path) -> None:
    project, drafts, source = _setup(tmp_path)
    with _canary_server() as server:
        base = f"http://127.0.0.1:{server.server_port}"
        vectors = {
            "img_src": f'<img src="{base}/raw.png">',
            "img_srcset": f'<img src="local.png" srcset="{base}/raw-1.png 1x, {base}/raw-2.png 2x">',
            "picture_source": f'<picture><source srcset="{base}/picture.png"><img src="local.png"></picture>',
            "div_style": f'<div style="background:url({base}/css.png)">x</div>',
            "span_style": f'<span style="background-image:url({base}/span.png)">x</span>',
            "svg_image": f'<svg><image href="{base}/svg.png"/></svg>',
            "iframe": f'<iframe src="{base}/frame.html"></iframe>',
            "video_poster": f'<video poster="{base}/poster.png"></video>',
            "object_data": f'<object data="{base}/object.bin"></object>',
            "link_stylesheet": f'<link rel="stylesheet" href="{base}/style.css">',
            "script_src": f'<script src="{base}/script.js"></script>',
            "raw_anchor_file": '<a href="file:///etc/passwd">x</a>',
            "uppercase": f'<DIV STYLE="BACKGROUND: URL({base}/upper.png)">x</DIV>',
        }
        roots = [project, drafts]
        for name, html in vectors.items():
            reason = _reason_for_failure(f"# HTML 资源\n\n{html}\n", source, roots)
            assert (
                "原始 HTML" in reason
                or "style 属性" in reason
                or "链接协议" in reason
            ), (name, reason)
        _assert_render_rejected(
            project,
            source,
            f"# HTML 端到端\n\n<img src=\"{base}/raw-e2e.png\">\n",
            "原始 HTML",
        )
        assert server.requests == []

        openxml = (
            "# 原始 OpenXML\n\n```{=openxml}\n"
            '<w:bookmarkStart w:id="0" w:name="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"/>\n'
            "```\n"
        )
        _assert_render_rejected(project, source, openxml, "原始内容块")
        assert server.requests == []


def test_autolinks_prose_math_code_and_valid_local_assets_render(tmp_path: Path) -> None:
    project, drafts, source = _setup(tmp_path)
    assets = drafts / "assets"
    assets.mkdir()
    (assets / "chart.png").write_bytes(PNG_1X1)
    (project / "shared").mkdir(exist_ok=True)
    (project / "shared" / "chart two.png").write_bytes(PNG_ALT)
    markdown = r"""# 安全渲染测试

## 正文与公式

当 $x < y$ 且 $a > b$ 时，正常 prose 中的 `<img src="https://canary.invalid/not-a-tag.png">` 只是行内代码。
自动链接：<https://example.test/report>，邮箱 <analyst@example.test>。

$$
\frac{a}{b} < \frac{c}{d}
$$

## 本地图片

![内联](assets/chart.png)

![完整引用][fig]

![折叠引用][fig2]

![快捷引用][chart]

![项目共享图](../shared/chart two.png)

[fig]: assets/chart.png
[fig2]: assets/chart.png
[chart]: assets/chart.png
"""
    source.write_text(markdown, encoding="utf-8", newline="\n")
    result = commands.render_command(project, kind="research-design", input_value=str(source))
    validation = result["docx_validation"]
    assert validation["math_count"] == 3
    assert validation["image_count_expected"] == 2
    assert validation["media_count"] >= 2
    deliverable = project / result["deliverable"]["path"]
    with zipfile.ZipFile(deliverable) as archive:
        document_xml = archive.read("word/document.xml").decode("utf-8")
        rels = archive.read("word/_rels/document.xml.rels").decode("utf-8")
    assert "not-a-tag.png" in document_xml or "not-a-tag.png" in "".join(
        re.findall(r"<w:t[^>]*>([^<]*)</w:t>", document_xml)
    )
    assert 'TargetMode="External"' in rels
    assert "https://example.test/report" in rels
    assert "mailto:analyst@example.test" in rels
    assert "file:" not in rels.lower()


def test_valid_reference_images_are_embedded_and_reused(tmp_path: Path) -> None:
    project, drafts, source = _setup(tmp_path)
    (drafts / "local.png").write_bytes(PNG_1X1)
    markdown = (
        "# 引用复用\n\n"
        "![完整][fig]\n\n![local][]\n\n![快捷][local]\n\n"
        "[fig]: local.png\n"
        "[local]: local.png\n"
    )
    for name, body in {
        "full": "![x][fig]\n\n[fig]: local.png",
        "collapsed": "![local][]\n\n[local]: local.png",
        "shortcut": "![local]\n\n[local]: local.png",
        "angle_and_title": '![x][fig]\n\n[fig]: <local.png> "caption"',
    }.items():
        source.write_text(f"# 合法引用 {name}\n\n{body}\n", encoding="utf-8", newline="\n")
        result = commands.render_command(project, kind="research-design", input_value=str(source))
        assert result["docx_validation"]["image_count_expected"] == 1, name
        assert result["docx_validation"]["media_count"] >= 1, name
    source.write_text(markdown, encoding="utf-8", newline="\n")
    result = commands.render_command(project, kind="research-design", input_value=str(source))
    assert result["docx_validation"]["image_count_expected"] == 1
    assert result["docx_validation"]["media_count"] == 1


def test_symlink_or_junction_escape_is_rejected(tmp_path: Path) -> None:
    project, drafts, source = _setup(tmp_path)
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG_ALT)
    link = drafts / "escape.png"
    body = "![x](escape.png)"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError) as exc:
        if os.name != "nt":
            pytest.skip(f"symlink creation is not permitted in this environment: {exc}")
        outside_dir = tmp_path / "outside-dir"
        outside_dir.mkdir()
        (outside_dir / "pic.png").write_bytes(PNG_ALT)
        junction = drafts / "junction"
        created = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction), str(outside_dir)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if created.returncode != 0:
            pytest.skip(f"neither symlink nor junction creation is permitted: {exc}")
        body = "![x](junction/pic.png)"
    reason = _reason_for_failure(f"# 符号链接越界\n\n{body}\n", source, [project, drafts])
    assert "符号链接" in reason or "超出项目目录与文档源目录" in reason


def _rewrite_zip(source: Path, target: Path, edits: dict[str, bytes]) -> None:
    with zipfile.ZipFile(source) as reader, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as writer:
        for info in reader.infolist():
            writer.writestr(info, edits.get(info.filename, reader.read(info.filename)))


def test_docx_validation_rejects_external_relationships_and_linked_images(tmp_path: Path) -> None:
    project, drafts, source = _setup(tmp_path)
    source.write_text(
        "# 关系校验\n\n![x](local.png)\n\n[链接](https://example.test/report) 与 <analyst@example.test>。\n",
        encoding="utf-8",
        newline="\n",
    )
    result = commands.render_command(project, kind="research-design", input_value=str(source))
    baseline = project / result["deliverable"]["path"]
    docx_engine.validate_docx(baseline)
    with zipfile.ZipFile(baseline) as archive:
        rels = archive.read("word/_rels/document.xml.rels").decode("utf-8")
        document_xml = archive.read("word/document.xml").decode("utf-8")
    image_rel = re.search(r'<Relationship[^>]*Type="[^"]*/image"[^>]*/>', rels)
    assert image_rel is not None
    image_xml = image_rel.group(0)
    image_target = re.search(r'Target="([^"]+)"', image_xml)
    assert image_target is not None
    image_rid = re.search(r'Id="([^"]+)"', image_xml)
    assert image_rid is not None
    assert f'r:embed="{image_rid.group(1)}"' in document_xml

    external_image = re.sub(
        r'Target="[^"]+"',
        'Target="http://127.0.0.1:9/canary.png" TargetMode="External"',
        image_xml,
    )
    cases: dict[str, dict[str, bytes]] = {
        "external_image": {"word/_rels/document.xml.rels": rels.replace(image_xml, external_image).encode("utf-8")},
        "external_linked_image": {
            "word/document.xml": document_xml.replace(
                f'r:embed="{image_rid.group(1)}"', f'r:link="{image_rid.group(1)}"', 1
            ).encode("utf-8")
        },
        "image_relationship_traversal": {
            "word/_rels/document.xml.rels": rels.replace(
                f'Target="{image_target.group(1)}"', 'Target="../../outside.png"', 1
            ).encode("utf-8")
        },
        "file_hyperlink": {
            "word/_rels/document.xml.rels": rels.replace(
                "https://example.test/report", "file:///etc/passwd"
            ).encode("utf-8")
        },
        "javascript_hyperlink": {
            "word/_rels/document.xml.rels": rels.replace(
                "mailto:analyst@example.test", "javascript:alert(1)"
            ).encode("utf-8")
        },
    }
    for name, edits in cases.items():
        mutated = tmp_path / f"{name}.docx"
        _rewrite_zip(baseline, mutated, edits)
        with pytest.raises(MrpError) as caught:
            docx_engine.validate_docx(mutated)
        assert caught.value.code == ErrorCode.RENDER_VALIDATION_FAILED, name
        assert caught.value.exit_code == 4, name
        assert "包含不安全的外部关系或图片引用" in caught.value.reason, name


def test_pandoc_conversion_is_sandboxed_isolated_and_receives_only_rewritten_ast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, drafts, source = _setup(tmp_path)
    source.write_text("# 沙箱探针\n\n![x](local.png)\n\n正文 $x^2$。\n", encoding="utf-8", newline="\n")
    original = pandoc_engine._run_bounded
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def spy(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append((list(command), dict(kwargs)))
        return original(command, **kwargs)

    monkeypatch.setattr(pandoc_engine, "_run_bounded", spy)
    commands.render_command(project, kind="research-design", input_value=str(source))
    convert_calls = [(command, kwargs) for command, kwargs in calls if "--to=docx" in command]
    # Official binaries normally convert once in the sandbox; distro builds whose
    # DOCX data lives outside the binary may trigger the one documented retry.
    assert 1 <= len(convert_calls) <= 2
    for index, (command, kwargs) in enumerate(convert_calls):
        assert ("--sandbox" in command) == (index == 0)
        assert "--from=json" in command
        assert not any(item.startswith("--resource-path") for item in command)
        assert str(source) not in command
        assert str(drafts / "local.png") not in command
        assert kwargs["input_text"].lstrip().startswith("{")
        assert '"pandoc-api-version"' in kwargs["input_text"]
        assert '"data:image/png;base64,' in kwargs["input_text"]
        cwd = Path(kwargs["cwd"])
        assert cwd.name.startswith("mrp-pandoc-docx-")
        assert Path(kwargs["env"]["HOME"]) == cwd / "home"
        assert Path(kwargs["env"]["TEMP"]) == cwd / "tmp"
        assert kwargs["max_stdout"] == safety.MAX_PANDOC_DIAGNOSTIC_BYTES
        assert kwargs["max_stderr"] == safety.MAX_PANDOC_DIAGNOSTIC_BYTES
    if len(convert_calls) == 2:
        first_command, first_kwargs = convert_calls[0]
        retry_command, retry_kwargs = convert_calls[1]
        assert [x for x in first_command if x != "--sandbox"] == retry_command
        assert first_kwargs["input_text"] == retry_kwargs["input_text"]
    parse_calls = [
        (command, kwargs)
        for command, kwargs in calls
        if "--to=json" in command
    ]
    assert parse_calls
    for command, kwargs in parse_calls:
        assert "--sandbox" in command
        assert Path(kwargs["cwd"]).name.startswith("mrp-pandoc-parse-")
        assert Path(kwargs["env"]["HOME"]) == Path(kwargs["cwd"]) / "home"
        assert kwargs["input_text"].startswith("# 沙箱探针") or '"pandoc-api-version"' in kwargs["input_text"]


def test_markdown_and_image_resource_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, drafts, source = _setup(tmp_path)
    too_big = "# 大文档\n\n" + "x" * (safety.MAX_MARKDOWN_BYTES + 1)
    reason = _reason_for_failure(too_big, source, [project, drafts])
    assert "超过资源上限" in reason

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(safety, "MAX_IMAGE_BYTES", 8)
        reason = _reason_for_failure("# 大图片\n\n![x](local.png)\n", source, [project, drafts])
        assert "超过单个文件上限" in reason

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(safety, "MAX_IMAGES", 1)
        reason = _reason_for_failure(
            "# 图片过多\n\n![a](local.png) and ![b](local.png)\n", source, [project, drafts]
        )
        assert "图片数量超过资源上限" in reason

    source.write_text("# 包限制\n\n正文。\n", encoding="utf-8", newline="\n")
    result = commands.render_command(project, kind="research-design", input_value=str(source))
    mutated = tmp_path / "unchanged.docx"
    mutated.write_bytes((project / result["deliverable"]["path"]).read_bytes())
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(safety, "MAX_DOCX_ENTRIES", 2)
        with pytest.raises(MrpError) as caught:
            docx_engine.validate_docx(mutated)
    assert "包结构不安全或超过资源上限" in caught.value.reason


def test_bounded_process_output_cap_and_timeout() -> None:
    with pytest.raises(safety.OutputLimitExceeded) as caught:
        safety.run_bounded_process(
            [sys.executable, "-c", "import sys; sys.stdout.write('x' * 200000)"],
            timeout=15,
            max_stdout=1024,
            max_stderr=1024,
        )
    assert caught.value.stream == "stdout"
    assert caught.value.limit == 1024
    with pytest.raises(subprocess.TimeoutExpired):
        safety.run_bounded_process(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            timeout=0.4,
            max_stdout=1024,
            max_stderr=1024,
        )


def test_libreoffice_conversion_uses_isolated_profile_cwd_env_and_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    soffice = layout_engine.find_soffice()
    if soffice is None:
        pytest.skip("LibreOffice is not installed in this environment")
    document_path = tmp_path / "probe.docx"
    document = Document()
    document.add_paragraph("LibreOffice isolation probe")
    document.save(str(document_path))
    original = layout_engine.run_bounded_process
    captured: list[tuple[list[str], dict[str, Any]]] = []

    def spy(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured.append((list(command), dict(kwargs)))
        return original(command, **kwargs)

    monkeypatch.setattr(layout_engine, "run_bounded_process", spy)
    pdf_path, workdir = layout_engine.convert_docx_to_pdf(soffice, document_path)
    try:
        assert pdf_path.is_file() and pdf_path.stat().st_size > 0
    finally:
        workdir.cleanup()
    assert len(captured) == 1
    command, kwargs = captured[0]
    assert "--headless" in command
    assert "--norestore" in command
    assert any(item.startswith("-env:UserInstallation=") for item in command)
    assert any(item.endswith("probe.docx") and "mrp-layout-" in item for item in command)
    cwd = Path(kwargs["cwd"])
    assert cwd.name.startswith("mrp-layout-")
    assert Path(kwargs["env"]["HOME"]) == cwd / "home"
    assert Path(kwargs["env"]["TEMP"]) == cwd / "tmp"
    assert kwargs["timeout"] == 180
    assert kwargs["max_stdout"] == 1024 * 1024
    assert kwargs["max_stderr"] == 1024 * 1024


def test_pandoc_docx_falls_back_without_sandbox_only_for_missing_reference_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.md"
    source.write_text("Safe prose.\n", encoding="utf-8")
    reference = tmp_path / "reference.docx"
    reference.write_bytes(b"placeholder")
    output = tmp_path / "out" / "document.docx"
    ast = {
        "pandoc-api-version": [1, 23, 1],
        "meta": {},
        "blocks": [{"t": "Para", "c": [{"t": "Str", "c": "Safe prose."}]}],
    }
    monkeypatch.setattr(pandoc_engine, "parse_markdown_ast", lambda *args, **kwargs: ast)
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert "Safe prose." in str(kwargs["input_text"])
        calls.append(command)
        if len(calls) == 1:
            return subprocess.CompletedProcess(
                command,
                1,
                stdout="",
                stderr="[ERROR] Could not find data file reference.docx\n",
            )
        target = Path(command[command.index("-o") + 1])
        target.write_bytes(b"PK\x03\x04fake-docx-for-fallback-unit-test")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(pandoc_engine, "_run_bounded", fake_run)
    pandoc_engine.run_pandoc_docx(
        "pandoc", source, output, reference, [tmp_path], "academic", []
    )
    assert len(calls) == 2
    assert "--sandbox" in calls[0]
    assert "--sandbox" not in calls[1]
    assert [part for part in calls[0] if part != "--sandbox"] == calls[1]
    assert "--from=json" in calls[1]
    assert output.read_bytes().startswith(b"PK\x03\x04")


@pytest.mark.parametrize(
    "diagnostic",
    [
        "[ERROR] Could not find data file reference.docx\n",
        "Could not find data file data/data/docx/[Content_Types].xml\n",
    ],
)
def test_pandoc_docx_retries_only_for_missing_embedded_or_distro_data(
    diagnostic: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.md"
    source.write_text("Safe prose.\n", encoding="utf-8")
    reference = tmp_path / "reference.docx"
    reference.write_bytes(b"placeholder")
    output = tmp_path / "out" / "document.docx"
    ast = {"pandoc-api-version": [1, 23, 1], "meta": {}, "blocks": []}
    monkeypatch.setattr(pandoc_engine, "parse_markdown_ast", lambda *args, **kwargs: ast)
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if len(calls) == 1:
            return subprocess.CompletedProcess(command, 97, stdout="", stderr=diagnostic)
        Path(command[command.index("-o") + 1]).write_bytes(b"PK\x03\x04docx")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(pandoc_engine, "_run_bounded", fake_run)
    pandoc_engine.run_pandoc_docx("pandoc", source, output, reference, [tmp_path], "academic", [])
    assert len(calls) == 2
    assert "--sandbox" in calls[0] and "--sandbox" not in calls[1]
    assert output.read_bytes().startswith(b"PK\x03\x04")


def test_pandoc_docx_does_not_fall_back_for_other_sandbox_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.md"
    source.write_text("Safe prose.\n", encoding="utf-8")
    reference = tmp_path / "reference.docx"
    reference.write_bytes(b"placeholder")
    output = tmp_path / "out" / "document.docx"
    ast = {"pandoc-api-version": [1, 23, 1], "meta": {}, "blocks": []}
    monkeypatch.setattr(pandoc_engine, "parse_markdown_ast", lambda *args, **kwargs: ast)
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(
            command, 1, stdout="", stderr="Could not fetch resource https://invalid.example/\n"
        )

    monkeypatch.setattr(pandoc_engine, "_run_bounded", fake_run)
    with pytest.raises(MrpError) as raised:
        pandoc_engine.run_pandoc_docx(
            "pandoc", source, output, reference, [tmp_path], "academic", []
        )
    assert raised.value.code == ErrorCode.RENDER_VALIDATION_FAILED.value
    assert len(calls) == 1
    assert "--sandbox" in calls[0]
    assert not output.exists()
