"""Write ASR sample scores without adding transcript data to the score summary."""

from __future__ import annotations

import json
from typing import TextIO

from sure_eval.evaluation.core.types import EditSampleCallback
from sure_eval.evaluation.nodes.scoring.streaming_rtf import TimingBundle


def _original_texts(path: str) -> dict[str, str]:
    texts = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            key, sep, text = line.rstrip("\r\n").partition("\t")
            if sep and key.strip():
                texts[key.strip()] = text
    return texts


def edit_sample_writer(
    output: TextIO, metric: str, ref_file: str, hyp_file: str
) -> EditSampleCallback:
    references = _original_texts(ref_file)
    hypotheses = _original_texts(hyp_file)

    def write(key: str, ref: str, hyp: str, counts: dict[str, int]) -> None:
        errors = counts["sub"] + counts["del"] + counts["ins"]
        row = {
            "key": key,
            "metric": metric,
            "score": errors / counts["all"] if counts["all"] else None,
            "reference": references[key],
            "hypothesis": hypotheses.get(key, ""),
            "normalized_reference": ref,
            "normalized_hypothesis": hyp,
            "hyp_missing": key not in hypotheses,
            "details": counts,
        }
        output.write(json.dumps(row, ensure_ascii=False) + "\n")

    return write


def write_rtf_samples(output: TextIO, bundle: TimingBundle) -> None:
    for timing in bundle.rows:
        row = {
            "key": timing.key,
            "metric": "rtf",
            "score": timing.rtf,
            "details": {
                "audio_seconds": timing.audio_seconds,
                "total_compute_s": timing.total_compute_s,
            },
        }
        output.write(json.dumps(row, ensure_ascii=False) + "\n")
