"""How often the rules are right, on labelled examples.

The examples are invented and were written by the author of the rules, the test
part before the rules. They show whether the rules generalise to other wording;
they do not show the quality on real news. Labels of real announcements by an
independent person are still missing.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Callable, Dict, List, Sequence, Tuple

from .classify import EVENTS, SENTIMENTS, analyse
from .examples import EXAMPLES

DEVELOPMENT, TEST = "gelistirme", "test"


@dataclass(frozen=True)
class Example:
    part: str
    event: str
    sentiment: str
    text: str


def read_examples(content: str = EXAMPLES) -> List[Example]:
    examples = []
    for line in content.splitlines():
        part, event, sentiment, text = line.split("|", 3)
        if part not in (DEVELOPMENT, TEST) or event not in EVENTS or sentiment not in SENTIMENTS or not text:
            raise ValueError(f"Invalid example: {line[:80]!r}")
        examples.append(Example(part, event, sentiment, text))
    return examples


def interval(right: int, total: int) -> Tuple[float, float]:
    """Return the 95% Wilson interval of a share."""
    if not total:
        return 0.0, 1.0
    z, share = 1.96, right / total
    middle = (share + z * z / (2 * total)) / (1 + z * z / total)
    spread = z * (share * (1 - share) / total + z * z / (4 * total * total)) ** 0.5 / (1 + z * z / total)
    return max(0.0, middle - spread), min(1.0, middle + spread)


def quality(truth: Sequence[str], found: Sequence[str]) -> Dict[str, object]:
    """Return accuracy with its interval, macro F1, and precision and recall per class."""
    if len(truth) != len(found) or not truth:
        raise ValueError("Need one answer for every example")
    classes = {}
    for name in sorted(set(truth)):
        hits = sum(t == f == name for t, f in zip(truth, found))
        said, real = list(found).count(name), list(truth).count(name)
        precision, recall = hits / said if said else 0.0, hits / real
        f1 = 2 * precision * recall / (precision + recall) if hits else 0.0
        classes[name] = {"precision": precision, "recall": recall, "f1": f1, "examples": real}
    right = sum(t == f for t, f in zip(truth, found))
    return {
        "examples": len(truth),
        "accuracy": right / len(truth),
        "interval": interval(right, len(truth)),
        "macro_f1": sum(entry["f1"] for entry in classes.values()) / len(classes),
        "classes": classes,
    }


def rules(texts: Sequence[str], field: str) -> List[str]:
    return [getattr(analyse(text), field) for text in texts]


def always_the_most_frequent(train: Sequence[Example], texts: Sequence[str], field: str) -> List[str]:
    most = Counter(getattr(example, field) for example in train).most_common(1)[0][0]
    return [most] * len(texts)


def learned(train: Sequence[Example], texts: Sequence[str], field: str) -> List[str]:
    """Letter sequences with logistic regression, trained on the development part only."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    from .text import fold

    vectors = TfidfVectorizer(preprocessor=fold, analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
    model = make_pipeline(vectors, LogisticRegression(class_weight="balanced", max_iter=1000))
    model.fit([example.text for example in train], [getattr(example, field) for example in train])
    return [str(label) for label in model.predict(list(texts))]


def compare(part: str = TEST) -> Dict[str, Dict[str, Dict[str, object]]]:
    """Return the quality of every method for events and sentiment."""
    examples = read_examples()
    train = [example for example in examples if example.part == DEVELOPMENT]
    chosen = [example for example in examples if example.part == part]
    texts = [example.text for example in chosen]
    methods: Dict[str, Callable[[str], List[str]]] = {
        "en sık sınıf": lambda field: always_the_most_frequent(train, texts, field),
        "kurallar": lambda field: rules(texts, field),
        "öğrenen basit model": lambda field: learned(train, texts, field),
    }
    return {
        field: {name: quality([getattr(e, field) for e in chosen], method(field)) for name, method in methods.items()}
        for field in ("event", "sentiment")
    }
