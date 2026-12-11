from collections.abc import Sequence
import re
import unicodedata


_TECHNICAL_TERMS = re.compile(
    r"((?<!\w)(?:\.net\d*(?:\.[^\W_]+)*|[cg]\+\+\d*|[cfjqx]#\d*"
    r"|[^\W_]+(?:\.[^\W_]+)+)(?!\w))"
)


class TextProcessor:
    """Production title-only normalization equivalent to the frozen pipeline."""

    def normalize_batch(self, roles: Sequence[str], /) -> tuple[str, ...]:
        if isinstance(roles, (str, bytes, bytearray)) or not isinstance(roles, Sequence):
            raise TypeError("roles must be a sequence of strings")
        normalized: list[str] = []
        for index, role in enumerate(roles):
            if not isinstance(role, str):
                raise TypeError(f"role at index {index} must be a string")
            text = unicodedata.normalize("NFKC", role).lower()
            parts = _TECHNICAL_TERMS.split(text)
            for part_index in range(0, len(parts), 2):
                parts[part_index] = "".join(
                    character
                    if character.isalnum()
                    or unicodedata.category(character).startswith("M")
                    else " "
                    for character in parts[part_index]
                )
            normalized.append(" ".join(" ".join(parts).split()))
        return tuple(normalized)

    def normalize_one(self, role: str, /) -> str:
        return self.normalize_batch((role,))[0]
