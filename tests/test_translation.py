import httpx
import pytest

from paperflow import translation as tr
from paperflow.core import Block, Document, PaperError, Token, valid_markers
from paperflow.latex import rendered_span
from paperflow.translation import Translation, read_glossary, translate, valid_numbers


class Dummy:
    max_chars = 400
    batch_size = 5

    def __init__(self, fn):
        self.fn = fn
        self.calls = []

    def generate(self, values, terms, kind="paragraph"):
        self.calls.extend(values)
        return [self.fn(v) for v in values]


def fake(monkeypatch, fn, glossary=None):
    model = Dummy(fn)
    monkeypatch.setattr(tr, "get_engine", lambda name: model)
    return Translation("hy", glossary or {}), model


@pytest.mark.parametrize(
    "original,result,ok",
    [
        ("Depth 8 and 4 blocks", "深度为8，共4块", True),
        ("Depth 8 and 4 blocks", "深度为4，共4块", False),
        ("-3 to +4", "从−3到4", True),
        ("-2.5", "原值为2.5", False),
        ("one step and eight heads", "1步和8个头", True),
        ("40K", "4 万", True),
        ("17M sentences", "约1700万句", True),
        ("17M sentences", "170万句", False),
        ("4.5 million", "450万", True),
        ("2.5 billion", "25亿", True),
        ("10–15 items", "10 至 15 项", True),
        ("a total of 1,234,567", "共1234567", True),
        ("⟦42⟧ in the text", "文中⟦42⟧有42个", False),
        ("10% density", "密度", False),
        ("10% density", "密度为10", False),
        ("10% with 3 runs", "运行10次，提升3%", False),
        ("3.5 percent gain", "增益为3.50％", True),
        ("4B training tokens", "40 亿训练词元", True),
    ],
)
def test_numeric_facts(original, result, ok):
    assert valid_numbers(original, result) == ok


@pytest.mark.parametrize("text", ["⟦1⟧⟦0⟧", "⟦0⟧", "⟦0⟧⟦1⟧⟧", "⟦0⟧⟦1⟧⟦1⟧", "⟦0⟧⟦01⟧"])
def test_ordered_protected_tokens(text):
    assert not valid_markers("A⟦0⟧B⟦1⟧", text)


def test_pack_locks_glossary_but_not_substrings(monkeypatch):
    engine, _ = fake(
        monkeypatch,
        lambda s: s,
        read_glossary("Attention = 专注\nmulti-head attention → 多头注意力\nLayerNorm\t层归一化"),
    )
    value = "Multi-head attention and Attention, attentional LayerNorm ⟦0⟧⟦1⟧. https://test.org"
    marked, tokens = engine.pack(value)
    assert tokens == ["多头注意力", "专注", "层归一化", "⟦0⟧⟦1⟧", "https://test.org"]
    assert "attentional" in marked
    assert (
        engine.unpack(value, "Z0Z与Z1Z加Z2Z Z3Z。Z4Z", tokens)
        == "多头注意力与专注加层归一化 ⟦0⟧⟦1⟧。https://test.org"
    )
    assert engine.unpack(value, "Z0Z与Z1Z加Z2Z Z4Z。Z3Z", tokens) is None
    assert engine.unpack(value, "Z0Z与Z1Z加Z2Z。Z4Z", tokens) is None


@pytest.mark.parametrize("bad", ["missing", "= bad", "term=", "term=⟦5⟧", "x" * 170 + "=值"])
def test_bad_terms(bad):
    with pytest.raises(PaperError):
        read_glossary(bad)


def test_recovery_cannot_lose_math_or_rewrite_number(monkeypatch, tmp_path):
    # Force a model to change the number and drop the protected equation.
    engine, model = fake(monkeypatch, lambda _: "数据为999")
    block = Block("paragraph", "At 12 steps ⟦0⟧ is stable.", tokens=[Token("math", "$x$", "x")])
    doc = Document("latex", "sample", [block])
    checkpoint = tmp_path / "resume.json"
    translate(doc, "hy", {}, checkpoint=checkpoint)
    assert len(model.calls) > 1
    assert doc.warnings and doc.blocks[0].note
    assert "$x$" in rendered_span(block)
    assert "12" in block.target and "999" not in block.target
    assert valid_markers(block.source, block.target)
    assert Document.load(checkpoint).blocks[0].target == block.target


def test_no_duplicate_work_and_matching_text(monkeypatch):
    t, model = fake(monkeypatch, lambda s: "源文翻译")
    assert t.batch(["Same sentence."] * 3) == ["源文翻译"] * 3
    assert t.batch(["Same sentence."]) == ["源文翻译"]
    assert model.calls == ["Same sentence."]


def test_single_sentence_and_glossary(monkeypatch):
    t, _ = fake(monkeypatch, lambda s: "使用 Z0Z 作为 Z1Z。", {"transformer": "Transformer 模型"})
    value = "We use the transformer as ⟦0⟧."
    assert t.batch([value]) == ["使用 Transformer 模型 作为 ⟦0⟧。"]
    assert t.batch(["Introduction", "Conclusion", "Transformer", "GPU", "⟦0⟧"]) == [
        "引言",
        "结论",
        "Transformer 模型",
        "GPU",
        "⟦0⟧",
    ]


def test_split_avoids_citations():
    pieces = tr.split_units(
        "According to Fig. 2 and Eq. 4, data are shown. First, we describe our approach.", 400
    )
    assert len(pieces) == 2
    pieces = tr.split_units("x" * 98 + "⟦10⟧" + "y" * 120, 100)
    assert "⟦10⟧" in pieces[1]
    assert tr.join_units(["English.", "Next paragraph."]) == "English. Next paragraph."


def test_no_remote_default(monkeypatch):
    monkeypatch.setattr(
        tr, "engines", lambda: {"hy7": False, "hy": False, "local": False, "api": True}
    )
    with pytest.raises(PaperError):
        tr.default_engine()
    doc = Document("pdf", "paper", [Block("paragraph", "Text")])
    translate(doc, "none", {})
    assert not doc.translated and doc.stats()["translated"] == 0


def test_resume_preserves_review_flags(monkeypatch, tmp_path):
    from paperflow.pipeline import edit

    first = Block("paragraph", "The number is 9.", target="The number is 9.", note="保留原文")
    doc = Document("latex", "sample", [first, Block("paragraph", "The next paragraph.")])
    doc.metadata["resegmented"] = 3
    fake(monkeypatch, lambda s: "下一段。")
    checkpoint = tmp_path / "saved.json"
    translate(doc, "hy", {}, checkpoint=checkpoint)
    doc = Document.load(checkpoint)
    assert doc.metadata["resegmented"] == 3
    assert doc.metadata["kept"] == 1 and len(doc.warnings) == 1
    translate(doc, "hy", {}, checkpoint=checkpoint)
    assert len(doc.warnings) == 1
    edit(doc, [{"index": 0, "text": "该数字为 9。"}])
    assert not doc.warnings and doc.metadata["kept"] == 0


def test_ordinal_and_title_punctuation(monkeypatch):
    engine, _ = fake(monkeypatch, lambda s: "网络结构。")
    assert engine.pack("at layer 5 of 6") == ("at Z0Z", ["第5层（共6层）"])
    assert engine.pack("Step 3 of 8") == ("Z0Z", ["第3步（共8步）"])
    doc = Document("latex", "sample", [Block("title", "Network structure")])
    translate(doc, "hy", {})
    assert doc.blocks[0].target == "网络结构"


def test_compatible_request_contains_only_text_and_relevant_terms(monkeypatch):
    monkeypatch.setenv("PAPERFLOW_API_BASE", "https://mock.example/v1/")
    monkeypatch.setenv("PAPERFLOW_API_MODEL", "example-model")
    monkeypatch.setenv("PAPERFLOW_API_KEY", "example-key")
    api = tr.Compatible()
    sent = []

    def mock_request(url, **kwargs):
        assert url == "https://mock.example/v1/chat/completions"
        assert kwargs["headers"]["Authorization"] == "Bearer example-key"
        body = kwargs["json"]
        assert body["model"] == "example-model" and "example-key" not in str(body)
        system, user = body["messages"]
        assert user["role"] == "user" and system["role"] == "system"
        assert "attention=注意力" in system["content"] and "unrelated" not in str(body)
        sent.append(user["content"])
        req = httpx.Request("POST", url)
        return httpx.Response(
            200, request=req, json={"choices": [{"message": {"content": "注意力为 Z0Z。"}}]}
        )

    monkeypatch.setattr(httpx, "post", mock_request)
    monkeypatch.setattr(tr, "get_engine", lambda name: api)
    eq = Token("math", r"$\frac{x}{y}$", r"\frac{x}{y}")
    doc = Document(
        "latex", "private-name.tex", [Block("paragraph", "Attention is ⟦0⟧.", tokens=[eq])]
    )
    translate(doc, "api", {"unrelated": "无关术语"})
    assert len(sent) == 1 and "Z0Z" in sent[0]
    assert r"\frac" not in sent[0] and doc.name not in sent[0]
    assert rendered_span(doc.blocks[0]) == "注意力为 " + eq.raw + "。"


def test_compatible_failure_does_not_echo_secrets(monkeypatch):
    monkeypatch.setenv("PAPERFLOW_API_BASE", "https://mock.example/v1")
    monkeypatch.setenv("PAPERFLOW_API_MODEL", "example")
    monkeypatch.setenv("PAPERFLOW_API_KEY", "example-key")

    def invalid(*args, **kwargs):
        raise httpx.ConnectTimeout("message with example-key")

    monkeypatch.setattr(httpx, "post", invalid)
    with pytest.raises(PaperError, match="API") as failure:
        tr.Compatible().generate(["Text"], {})
    assert "example-key" not in str(failure.value)


@pytest.mark.parametrize(
    "source,result,ok",
    [
        ("15--35 ms", "15 至 35 毫秒", True),
        ("0.12--0.18", "0.12–0.18", True),
        ("0.12--0.18", "0.12 至 -0.18", False),
        ("-12--3", "-12 至 3", True),
        ("-12--3", "12 至 3", False),
        ("30--40%", "30–40%", True),
        ("Weights are -2 and -3", "权重为 -2 和 3", False),
    ],
)
def test_tex_ranges_are_distinct_from_unary_minus(source, result, ok):
    assert valid_numbers(source, result) == ok


def test_protect_whole_tex_range(monkeypatch):
    translator, model = fake(monkeypatch, lambda s: s.replace("The latency is", "延迟为"))
    result = translator.batch(["The latency is 15--35 ms."])[0]
    assert "15–35" in result and "35" not in model.calls[0]


def test_numeric_units_sent_to_model_and_restored(monkeypatch):
    _, model = fake(monkeypatch, lambda q: "成功率从 81％ 提高到 98.2%，见 Z0Z。")
    block = Block(
        "paragraph",
        "Success rose from 81.0⟦0⟧ to 98.2⟦1⟧, see ⟦2⟧.",
        tokens=[
            Token("symbol", r"\%", "%"),
            Token("symbol", r"\%", "%"),
            Token("ref", r"\ref{x}", "x"),
        ],
    )
    translate(Document("latex", "paper", [block]), "hy", {})
    assert len(model.calls) == 1 and "81.0%" in model.calls[0] and "98.2%" in model.calls[0]
    assert rendered_span(block) == r"成功率从 81.0\% 提高到 98.2\%，见 \ref{x}。"


def test_conflicting_percentage_order_is_flagged(monkeypatch):
    fake(monkeypatch, lambda q: "B为50%，A为70%。")
    block = Block(
        "paragraph",
        "Method A: 70⟦0⟧ Method B: 50⟦1⟧.",
        tokens=[Token("symbol", r"\%", "%") for _ in range(2)],
    )
    doc = Document("latex", "paper", [block])
    translate(doc, "hy", {})
    assert block.target == block.source and block.note
    assert doc.metadata["kept"] == 1
