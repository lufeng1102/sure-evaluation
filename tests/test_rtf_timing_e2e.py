from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from sure_eval.cli import app

SAMPLE_RATE = 16000


def _timing_row(
    key: str,
    *,
    audio_s: float = 4.0,
    compute_s: float = 0.24,
    chunk_ms: int = 960,
    n_chunks: int = 4,
) -> dict:
    per_chunk = compute_s / n_chunks
    return {
        "key": key,
        "schema_version": 1,
        "audio_samples": int(audio_s * SAMPLE_RATE),
        "chunk_ms_model": chunk_ms,
        "feed_ms": 100,
        "num_threads": 1,
        "t_accept_s": 0.0,
        "t_decode_s": round(compute_s, 6),
        "total_compute_s": round(compute_s, 6),
        "num_encoder_chunks": n_chunks,
        "chunk_compute_s": [round(per_chunk, 6)] * n_chunks,
        "warm": True,
        "tail_padding_s": chunk_ms / 1000 + 0.4,
    }


def _write_timing(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def _describe_rtf_spec(tmp_path: Path) -> Path:
    spec = tmp_path / "pipeline_rtf.json"
    result = CliRunner().invoke(
        app,
        ["metric", "describe", "asr", "--language", "en", "--metric", "rtf",
         "--output", str(spec)],
    )
    assert result.exit_code == 0, result.stdout
    assert spec.is_file()
    return spec


def test_timing_jsonl_reaches_report_json(tmp_path: Path) -> None:
    """端到端：--timing-jsonl 进，report.json 出，且标识与分数符合预期。"""
    # 四条等长、等耗时的记录：RTF = 0.24 / 4.0 = 0.06，时长加权的结果与单条相同，
    # 因此期望值可以精确断言，不受加权方式影响。
    timing = _write_timing(
        tmp_path / "timing.jsonl",
        [_timing_row(f"utt{i}", audio_s=4.0, compute_s=0.24) for i in range(4)],
    )
    spec = _describe_rtf_spec(tmp_path)
    out_dir = tmp_path / "out"

    result = CliRunner().invoke(
        app,
        ["metric", "run", "--pipeline", str(spec), "--timing-jsonl", str(timing),
         "--output-dir", str(out_dir), "--json"],
    )
    assert result.exit_code == 0, result.stdout

    report_path = out_dir / "report.json"
    assert report_path.is_file(), "the route must persist report.json"

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["pipeline_id"] == "asr.en.rtf.streaming_rtf_v1"
    assert report["metric"] == "rtf"
    assert report["task"] == "ASR"
    assert report["score"] == pytest.approx(0.06, rel=1e-6)

    scoring = report["details"]["scoring_result"]
    assert scoring["n_utt"] == 4
    assert scoring["realtime_ok"] is True
    assert scoring["rtf_chunk_p99"] < 1.0


def test_report_score_tracks_input_duration_weights(tmp_path: Path) -> None:
    """长音频占权重更大：加权结果应靠近长句的 RTF。"""
    timing = _write_timing(
        tmp_path / "timing.jsonl",
        [
            _timing_row("short", audio_s=1.0, compute_s=0.3, n_chunks=1),   # rtf 0.30
            _timing_row("long", audio_s=9.0, compute_s=0.27, n_chunks=9),   # rtf 0.03
        ],
    )
    spec = _describe_rtf_spec(tmp_path)
    out_dir = tmp_path / "out"

    result = CliRunner().invoke(
        app,
        ["metric", "run", "--pipeline", str(spec), "--timing-jsonl", str(timing),
         "--output-dir", str(out_dir), "--json"],
    )
    assert result.exit_code == 0, result.stdout

    report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    weighted = (0.3 + 0.27) / (1.0 + 9.0)
    arithmetic = (0.30 + 0.03) / 2
    assert report["score"] == pytest.approx(weighted, rel=1e-6)
    assert report["score"] < arithmetic

    samples = out_dir / "sample_scores.jsonl"
    rows = [json.loads(line) for line in samples.read_text(encoding="utf-8").splitlines()]
    assert rows[0] == {
        "key": "short",
        "metric": "rtf",
        "score": 0.3,
        "details": {"audio_seconds": 1.0, "total_compute_s": 0.3},
    }
    assert rows[1]["key"] == "long"
    assert rows[1]["score"] == pytest.approx(0.03)


def test_missing_timing_jsonl_fails_loudly(tmp_path: Path) -> None:
    """缺少 timing 输入时必须报错，而不是静默给出 0 分。"""
    spec = _describe_rtf_spec(tmp_path)
    result = CliRunner().invoke(
        app,
        ["metric", "run", "--pipeline", str(spec),
         "--output-dir", str(tmp_path / "out"), "--json"],
    )
    assert result.exit_code != 0
    assert not (tmp_path / "out" / "report.json").exists()
