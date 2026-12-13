"""多格式提取器测试（xlsx/ofd 无需外部依赖；doc/图片 仅验证优雅降级）。"""
import logging
import zipfile

import openpyxl
import pytest

from extractors import extract_sample, log


@pytest.fixture
def extractor_warnings(caplog, monkeypatch):
    monkeypatch.setattr(log, "propagate", True)
    caplog.set_level(logging.WARNING, logger=log.name)
    return caplog


def test_txt(tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("起诉状内容", encoding="utf-8")
    assert "起诉状" in extract_sample(p)


def test_xlsx(tmp_path):
    p = tmp_path / "费用.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "明细"
    ws.append(["项目", "金额"])
    ws.append(["律师费", 5000])
    wb.save(str(p))
    out = extract_sample(p)
    assert "律师费" in out
    assert "明细" in out


def test_empty_txt_returns_empty_without_warning(tmp_path, extractor_warnings):
    p = tmp_path / "空白.txt"
    p.touch()
    assert extract_sample(p) == ""
    assert extractor_warnings.records == []


def test_txt_truncates_on_unicode_character_boundaries(tmp_path):
    p = tmp_path / "虚构文本.txt"
    p.write_text("样例 café — 后续内容", encoding="utf-8")
    assert extract_sample(p, n_chars=7) == "样例 café"


def test_empty_xlsx_returns_empty_without_warning(tmp_path, extractor_warnings):
    p = tmp_path / "空工作簿.xlsx"
    wb = openpyxl.Workbook()
    try:
        wb.save(p)
    finally:
        wb.close()

    assert extract_sample(p) == ""
    assert extractor_warnings.records == []


def test_xlsx_skips_blank_sheet_before_valid_sheet(tmp_path):
    p = tmp_path / "虚构工作簿.xlsx"
    wb = openpyxl.Workbook()
    try:
        wb.active.title = "空白"
        wb.active.append(["  "])
        ws = wb.create_sheet("有效内容")
        ws.append(["示例编号", "数量"])
        ws.append(["DEMO-07", 0])
        wb.save(p)
    finally:
        wb.close()

    assert extract_sample(p) == "[表: 有效内容]\n示例编号 | 数量\nDEMO-07 | 0"


def test_unreadable_txt_warns_and_next_file_still_extracts(tmp_path, extractor_warnings):
    unreadable = tmp_path / "无法读取.txt"
    unreadable.mkdir()  # 目录命名为 .txt，以触发读取失败，无需权限变更。
    good = tmp_path / "后续文件.txt"
    good.write_text("后续文本：DEMO-08", encoding="utf-8")

    assert extract_sample(unreadable) == ""
    assert extract_sample(good) == "后续文本：DEMO-08"
    assert len(extractor_warnings.messages) == 1
    assert f"提取文本失败 {unreadable.name}:" in extractor_warnings.messages[0]


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (b"\xff\xfe", ""),
        ("样例 café\r\n".encode("utf-8") + b"\xff\r" + "尾行".encode("utf-8"), "样例 café\n\n尾行"),
    ],
    ids=["invalid-only", "recover-valid-text"],
)
def test_invalid_utf8_warns_and_next_file_still_extracts(tmp_path, extractor_warnings, payload, expected):
    invalid = tmp_path / "非法内容.txt"
    invalid.write_bytes(payload)
    good = tmp_path / "后续文件.txt"
    good_text = "后续文本：DEMO-09 \ufffd"
    good.write_text(good_text, encoding="utf-8")

    assert extract_sample(invalid) == expected
    assert extract_sample(good) == good_text
    assert len(extractor_warnings.messages) == 1
    assert extractor_warnings.records[0].levelno == logging.WARNING
    assert invalid.name in extractor_warnings.messages[0]
    assert "UTF-8" in extractor_warnings.messages[0]


def test_ofd(tmp_path):
    """构造一个最小 OFD（zip + Content.xml with TextCode）。"""
    p = tmp_path / "电子公文.ofd"
    content_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Page xmlns="http://www.ofdspec.org/2016">'
        '<Content><TextObject><TextCode>判决如下</TextCode></TextObject></Content>'
        '</Page>'
    )
    with zipfile.ZipFile(str(p), "w") as zf:
        zf.writestr("Doc_0/Pages/Page_0/Content.xml", content_xml)
    out = extract_sample(p)
    assert "判决如下" in out


def test_unsupported_returns_empty(tmp_path):
    p = tmp_path / "x.zip"
    p.write_bytes(b"PK\x03\x04nonsense")
    assert extract_sample(p) == ""


def test_doc_graceful_without_word(tmp_path):
    # 无 Word/pywin32 时不应抛异常，返回空串
    p = tmp_path / "old.doc"
    p.write_bytes(b"\xd0\xcf\x11\xe0fake-doc")
    assert extract_sample(p) == ""


def test_image_graceful_without_ocr(tmp_path):
    # 无 pytesseract 时不应抛异常
    p = tmp_path / "scan.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    result = extract_sample(p)
    assert isinstance(result, str)


def test_corrupt_file_no_crash(tmp_path, extractor_warnings):
    p = tmp_path / "bad.xlsx"
    p.write_bytes(b"not a real xlsx")
    assert extract_sample(p) == ""
    assert len(extractor_warnings.messages) == 1
    assert f"提取文本失败 {p.name}:" in extractor_warnings.messages[0]
