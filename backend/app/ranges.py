"""호기 번호 표기 변환: "3, 5~8" <-> [3, 5, 6, 7, 8]"""

import re
from collections.abc import Iterable

MAX_COUNT = 100


def parse_numbers(text: str) -> list[int]:
    numbers: set[int] = set()
    for part in re.split(r"[,，]", text):
        part = part.strip().replace("호기", "")
        if not part:
            continue
        match = re.fullmatch(r"([0-9]{1,4})(?:\s*[~\-～]\s*([0-9]{1,4}))?", part.strip())
        if not match:
            raise ValueError(f"'{part}'은(는) 호기 번호로 읽을 수 없습니다. 예: 6~8 또는 6, 9")
        first = int(match[1])
        last = int(match[2] or first)
        if first < 1 or last < first:
            raise ValueError(f"'{part}'의 범위가 올바르지 않습니다.")
        numbers.update(range(first, last + 1))
        if len(numbers) > MAX_COUNT:
            raise ValueError(f"한 번에 {MAX_COUNT}대까지만 입력할 수 있습니다.")
    return sorted(numbers)


def format_numbers(numbers: Iterable[int]) -> str:
    """[3, 5, 6, 7, 8] -> "3, 5~8" (WPF 버전과 같은 표기)"""
    runs: list[list[int]] = []
    for n in sorted(set(numbers)):
        if runs and runs[-1][-1] == n - 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    return ", ".join(f"{r[0]}~{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs)
