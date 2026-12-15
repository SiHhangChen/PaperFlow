import gzip
import io
import stat
import tarfile
import zipfile

import httpx
import pytest

from paperflow import inputs
from paperflow.core import PaperError
from paperflow.inputs import arxiv_id, fetch_arxiv, safe_name, unpack


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("arXiv: 1706.03762", "1706.03762"),
        ("https://arxiv.org/abs/1706.03762v7?ref=something", "1706.03762v7"),
        ("https://arxiv.org/pdf/2201.1234.pdf#page=1", "2201.1234"),
        ("https://arxiv.org/e-print/math.GT/0309136v1", "math.GT/0309136v1"),
        ("hep-th/9901001", "hep-th/9901001"),
    ],
)
def test_arxiv_links(raw, expected):
    assert arxiv_id(raw) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "0",
        "https://other.org/abs/1706.03762",
        "file:///etc/passwd",
        "https://arxiv.org/abs/../1706.03762",
        "http://arxiv.org:99/pdf/1706.03762",
        r"..\paper.tex",
        "1706.03762?text",
        "arxiv:1706.03762/other",
        "https://[broken/abs/1706.03762",
    ],
)
def test_reject_invalid_ids(value):
    with pytest.raises(PaperError):
        arxiv_id(value)


@pytest.mark.parametrize(
    "filename",
    ["../bad", "/abs", "a/../../file", "a\\..\\file", "C:/file", "test\0name", ".", "//site/name"],
)
def test_archive_paths(filename):
    with pytest.raises(PaperError):
        safe_name(filename)


def test_zip_duplicate_and_symlink(tmp_path):
    path = tmp_path / "a.zip"
    info = zipfile.ZipInfo("paper/evil.tex")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(info, "main.tex")
    with pytest.raises(PaperError, match="链接"):
        unpack(path, "a.zip", tmp_path / "out")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("./paper.tex", "One")
        z.writestr("paper.tex", "Two")
    with pytest.raises(PaperError, match="重复"):
        unpack(path, "a.zip", tmp_path / "out2")


@pytest.mark.parametrize(
    "typ", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE]
)
def test_tar_links_and_special_files(tmp_path, typ):
    path = tmp_path / "project"
    with tarfile.open(path, "w:gz") as tf:
        item = tarfile.TarInfo("file.tex")
        item.type = typ
        item.linkname = "../other"
        tf.addfile(item)
    with pytest.raises(PaperError, match="链接"):
        unpack(path, "x.tar.gz", tmp_path / "out")


def test_decompressed_limit(tmp_path, monkeypatch):
    path = tmp_path / "project"
    with tarfile.open(path, "w:gz") as tf:
        item = tarfile.TarInfo("paper.tex")
        item.size = 100
        tf.addfile(item, io.BytesIO(b"x" * 100))
    monkeypatch.setattr(inputs, "MAX_UNPACKED", 90)
    with pytest.raises(PaperError, match="解压后"):
        unpack(path, "x.tar.gz", tmp_path / "out")


def test_directory_preserves_project_only(tmp_path):
    src = tmp_path / "in"
    src.mkdir()
    for filename in ("paper.tex", "src.sty", ".env", "key.pem", "image.pdf", "main.aux", "ref.bib"):
        (src / filename).write_text(filename)
    (src / "alias.tex").symlink_to(src / "paper.tex")
    unpack(src, "a", tmp_path / "out")
    assert {x.name for x in (tmp_path / "out").iterdir()} == {
        "paper.tex",
        "src.sty",
        "image.pdf",
        "ref.bib",
    }


def test_single_gzipped_tex(tmp_path):
    src = tmp_path / "upload"
    data = rb"\documentclass{article}\begin{document}Study.\end{document}"
    src.write_bytes(gzip.compress(data))
    unpack(src, "arxiv", tmp_path / "out")
    assert (tmp_path / "out/main.tex").read_bytes() == data


def test_interrupted_arxiv_download_never_cached(tmp_path, monkeypatch):
    class Interrupt(httpx.SyncByteStream):
        def __iter__(self):
            yield b"a" * 70000
            raise httpx.ReadTimeout("pause")

    dest = tmp_path / "paper"
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=Interrupt()))
    ) as client:
        monkeypatch.setattr(inputs.httpx, "stream", client.stream)
        with pytest.raises(PaperError):
            fetch_arxiv("1706.03762", dest)
    assert not dest.exists()
    assert not list(tmp_path.glob("*.part"))


def test_arxiv_download(tmp_path, monkeypatch):
    def handler(request):
        assert str(request.url) == "https://arxiv.org/pdf/1706.03762"
        return httpx.Response(200, content=b"%PDF-1.4\n")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(inputs.httpx, "stream", client.stream)
        dest = tmp_path / "paper"
        fetch_arxiv("1706.03762", dest, pdf=True)
        assert dest.read_bytes() == b"%PDF-1.4\n"
