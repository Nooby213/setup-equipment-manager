import pytest

from app.ranges import format_numbers, parse_numbers


@pytest.mark.parametrize(
    "text,expected",
    [("6~8", [6, 7, 8]), ("6, 9", [6, 9]), ("3, 5-6호기", [3, 5, 6]), ("", []), ("2,2", [2])],
)
def test_parse(text, expected):
    assert parse_numbers(text) == expected


@pytest.mark.parametrize("text", ["a", "8~6", "0", "1~2~3", "1~9999"])
def test_parse_invalid(text):
    with pytest.raises(ValueError):
        parse_numbers(text)


@pytest.mark.parametrize(
    "numbers,expected",
    [([3, 5], "3, 5"), ([8, 5, 6, 7], "5~8"), ([5, 6], "5~6"), ([3, 5, 6, 7, 8], "3, 5~8")],
)
def test_format(numbers, expected):
    assert format_numbers(numbers) == expected
