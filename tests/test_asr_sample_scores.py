from __future__ import annotations

import json
from pathlib import Path

import pytest

from sure_eval.evaluation.scripts.asr import run

ZH_CER = "asr.zh.cer.aispeech_norm_zh_v1.wenet_cer_v1"


def _run(tmp_path: Path, pipeline_id: str, ref: str, hyp: str) -> list[dict]:
    ref_file, hyp_file = tmp_path / "ref.txt", tmp_path / "hyp.txt"
    ref_file.write_text(ref, encoding="utf-8")
    hyp_file.write_text(hyp, encoding="utf-8")
    run(
        ref_file=str(ref_file),
        hyp_file=str(hyp_file),
        pipeline_id=pipeline_id,
        output_dir=str(tmp_path),
    )

    lines = (tmp_path / "sample_scores.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines]
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    result = report["details"]["scoring_result"]
    totals = result.get("mer_details", result)
    assert len(rows) == totals["num_ref_utts"]
    for name in ("all", "cor", "sub", "del", "ins"):
        assert sum(row["details"][name] for row in rows) == totals[name]
    assert report["score"] == pytest.approx(
        (totals["sub"] + totals["del"] + totals["ins"]) / totals["all"]
    )
    return rows


def test_cer_preserves_original_text_and_distinguishes_missing_from_empty(tmp_path: Path) -> None:
    rows = _run(
        tmp_path,
        ZH_CER,
        "样本一\t今天晴天。\n样本二\t再见\nempty\t明天\nzero\t\n",
        "extra\t多余\nempty\t\nzero\t好\n样本一\t今天阴天！\n",
    )
    assert [row["key"] for row in rows] == ["样本一", "样本二", "empty", "zero"]
    assert rows[0] == {
        "key": "样本一",
        "metric": "cer",
        "score": 0.25,
        "reference": "今天晴天。",
        "hypothesis": "今天阴天！",
        "normalized_reference": "今天晴天",
        "normalized_hypothesis": "今天阴天",
        "hyp_missing": False,
        "details": {"all": 4, "cor": 3, "sub": 1, "del": 0, "ins": 0},
    }
    for row in rows[1:3]:
        assert row["score"] == 1.0
        assert row["hypothesis"] == row["normalized_hypothesis"] == ""
        assert row["details"]["del"] == 2
    assert rows[1]["hyp_missing"] is True
    assert rows[2]["hyp_missing"] is False
    assert rows[3]["score"] is None
    assert rows[3]["details"]["ins"] == 1


@pytest.mark.parametrize(
    "pipeline_id,metric,ref,hyp,length",
    [
        ("asr.en.wer.whisper_norm_english_v1.wenet_wer_v1", "wer", "hello world", "hello", 2),
        ("asr.cs.mer.aispeech_norm_cs_v1.wenet_mer_v1", "mer", "你好 world", "你好", 3),
        ("asr.zh.cer.canonical_itn_zh_v2.token_cer_v1", "cer", "你好", "你", 2),
        ("asr.en.wer.canonical_itn_en_v2.token_mer_v1", "wer", "hello world", "hello", 2),
        ("asr.cs.mer.canonical_itn_cs_v2.token_mer_v1", "mer", "你好 world", "你好", 3),
    ],
)
def test_sample_counts_match_primary_metric(
    tmp_path: Path, pipeline_id: str, metric: str, ref: str, hyp: str, length: int
) -> None:
    if "canonical_itn" in pipeline_id:
        pytest.importorskip("cn2an")
        pytest.importorskip("rapidfuzz")
    rows = _run(tmp_path, pipeline_id, f"ok\t{ref}\nerr\t{ref}\n", f"err\t{hyp}\nok\t{ref}\n")
    assert [row["key"] for row in rows] == ["ok", "err"]
    assert [row["metric"] for row in rows] == [metric, metric]
    assert [row["score"] for row in rows] == pytest.approx([0, 1 / length])
    assert rows[1]["details"]["del"] == 1


def test_failed_run_does_not_publish_partial_rows(tmp_path: Path) -> None:
    _run(tmp_path, ZH_CER, "ok\t你好\n", "ok\t你好\n")
    samples = tmp_path / "sample_scores.jsonl"
    previous = samples.read_bytes()
    with pytest.raises(ValueError, match="zero reference tokens"):
        _run(tmp_path, ZH_CER, "zero\t\n", "zero\t好\n")
    assert samples.read_bytes() == previous
