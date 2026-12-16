from functools import cache
from importlib.resources import files
from pathlib import Path

# Marker files that identify a repository's main language.
LANGUAGE_MARKERS = {
    "python": ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt"),
}


@cache
def load_prompt(name: str) -> str:
    return files(__package__).joinpath(f"{name}.md").read_text()


def available_languages() -> list[str]:
    folder = files(__package__).joinpath("languages")
    return sorted(f.name.removesuffix(".md") for f in folder.iterdir() if f.name.endswith(".md"))


def detect_language(root: Path) -> str | None:
    """Guess the repository's language from marker files at its root."""
    for language, markers in LANGUAGE_MARKERS.items():
        if any((root / m).exists() for m in markers):
            return language
    return None


def language_guide(language: str | None) -> str:
    """Return the guidelines for a language, or "" when there are none."""
    if not language or language not in available_languages():
        return ""
    return load_prompt(f"languages/{language}")
