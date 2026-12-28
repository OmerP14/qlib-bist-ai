"""Published Turkish sentiment models for notebook 08, measured on our labelled examples.

Only for Google Colab, where ``transformers`` is already installed; the local bot
never uses this file. Every model is pinned to one revision, loaded from
safetensors only, and refused if it wants to run code of its own.
"""

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

from qlib_bist.news.evaluation import TEST, quality, read_examples

_FILES = ("config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
          "added_tokens.json", "vocab.txt", "spm.model")  # fmt: skip
_MAX_BYTES = 1_300_000_000


@dataclass(frozen=True)
class Candidate:
    """One published model. Licences are those stated by the uploader on 28 December 2026."""

    repository: str
    revision: str
    licence: str
    megabytes: int
    labels: Mapping[int, str]  # output -> our sentiment; empty for models that compare two sentences
    note: str


_USUAL = {0: "OLUMSUZ", 1: "NOTR", 2: "OLUMLU"}
CANDIDATES: Dict[str, Candidate] = {
    "electra-small": Candidate(
        "ayse-solmaz/turkish-sentiment-electra-small", "805c7a7d33e2a22b70e94b9797921057df97cc68", "MIT", 55, _USUAL,
        "En küçük aday; genel metin"),
    "bert-yorum": Candidate(
        "codealchemist01/turkish-sentiment-analysis", "92386d013c4d9d0403226dcb1b6e7c367e8dfcf2", "Apache-2.0", 443,
        _USUAL, "Genel metin"),
    "bert-genel": Candidate(
        "kaixkhazaki/turkish-sentiment", "c49756f85643fdc79ce91b3f745bf3e71a2382bd", "MIT", 443, _USUAL, "Genel metin"),
    "electra-urun": Candidate(
        "msamilim/electra-turkish-sentiment-optuna-hpo", "3776cb5a6d0d0216a22a894fab3e07d87634d215", "Apache-2.0", 443,
        _USUAL, "E-ticaret yorumları"),
    "bert-borsa": Candidate(
        "FurkanFatihCiftci/turkish_bert_stock_market_classification_sentiment",
        "26319fbc60ba71a379e46ada41eca8eb3bf9f3f7", "MIT", 443, _USUAL, "Borsa yorumları; eğitim verisi açıklanmamış"),
    "cok-dilli-nli": Candidate(
        "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7", "b5113eb38ab63efdd7f280f8c144ea8b13f978ce", "MIT",
        558, {}, "Çok dilli; eğitim gerektirmeden sınıflar"),
}  # fmt: skip
_STATEMENTS = {
    "OLUMLU": "Bu haber şirketin hissedarları için olumludur.",
    "NOTR": "Bu haber şirketin hissedarları için ne olumlu ne olumsuzdur.",
    "OLUMSUZ": "Bu haber şirketin hissedarları için olumsuzdur.",
}


def download(candidate: Candidate) -> Path:
    """Fetch the listed files of the pinned revision and check them before anything is loaded."""
    from huggingface_hub import snapshot_download

    folder = Path(
        snapshot_download(candidate.repository, revision=candidate.revision, allow_patterns=list(_FILES), token=False)
    )
    files = [path for path in folder.rglob("*") if path.is_file()]
    if {path.name for path in files} - set(_FILES) or not (folder / "model.safetensors").is_file():
        raise ValueError("Beklenmeyen dosyalar indi veya safetensors dosyası yok")
    if sum(path.stat().st_size for path in files) > _MAX_BYTES:
        raise ValueError("Model beklenenden büyük")
    for name in ("config.json", "tokenizer_config.json"):
        if "auto_map" in json.loads((folder / name).read_text(encoding="utf-8")):
            raise ValueError("Model kendi kodunu çalıştırmak istiyor; kullanılmaz")
    return folder


def sentiments(candidate: Candidate, texts: Sequence[str]) -> List[str]:
    """Return our sentiment classes for the texts."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    folder = str(download(candidate))
    options: Dict[str, Any] = {"local_files_only": True, "trust_remote_code": False}
    tokenizer = AutoTokenizer.from_pretrained(folder, **options)
    model = AutoModelForSequenceClassification.from_pretrained(folder, use_safetensors=True, **options).eval()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)

    def scores(first: List[str], second: Any = None) -> Any:
        batch = tokenizer(first, second, return_tensors="pt", padding=True, truncation=True, max_length=256)
        with torch.inference_mode():
            return model(**batch.to(device)).logits.softmax(-1).cpu()

    if candidate.labels:
        return [candidate.labels[int(row.argmax())] for row in scores(list(texts))]
    entailment = next(n for n, name in model.config.id2label.items() if name.lower() == "entailment")
    columns = {name: scores(list(texts), [text] * len(texts))[:, entailment] for name, text in _STATEMENTS.items()}
    return [max(columns, key=lambda name: float(columns[name][row])) for row in range(len(texts))]


def measure(name: str) -> Dict[str, Any]:
    """Measure one candidate on the test part of the examples."""
    candidate = CANDIDATES[name]
    examples = [example for example in read_examples() if example.part == TEST]
    begun = time.perf_counter()
    found = sentiments(candidate, [example.text for example in examples])
    seconds = time.perf_counter() - begun
    result = quality([example.sentiment for example in examples], found)
    low, high = result["interval"]  # type: ignore[misc]
    return {
        "model": name,
        "lisans": candidate.licence,
        "MB": candidate.megabytes,
        "doğruluk": result["accuracy"],
        "aralık": f"{low:.2f}–{high:.2f}",
        "makro F1": result["macro_f1"],
        "indirme dahil saniye": round(seconds, 1),
        "not": candidate.note,
    }
