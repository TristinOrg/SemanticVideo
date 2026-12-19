"""Same-volume replacement and portable source identity."""

import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile

from semanticvideo.schema import SemanticVideoDocument


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        temp.write_text(text, encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def fingerprint(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def relink(document: SemanticVideoDocument, source: Path) -> SemanticVideoDocument:
    expected = document.media.checksum
    if not expected or fingerprint(source) != expected.value.lower():
        raise ValueError("missing or mismatched source checksum")
    return document.model_copy(
        update={
            "media": document.media.model_copy(update={"uri": str(source.resolve())})
        }
    )


def verify(document: SemanticVideoDocument, base: Path) -> list[str]:
    problems = []
    for key, path, digest in [
        (
            "media",
            Path(document.media.uri),
            document.media.checksum.value if document.media.checksum else None,
        ),
        *((a.id, base / a.uri, a.checksum) for a in document.artifacts),
    ]:
        if not path.is_file():
            problems.append(f"{key} missing")
        elif not digest:
            problems.append(f"{key} unchecked")
        elif fingerprint(path) != digest.lower():
            problems.append(f"{key} changed")
    return problems
