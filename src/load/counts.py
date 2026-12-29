"""Check what an engine holds against the expected counts in config.yaml."""


class CountMismatch(Exception):
    pass


def check_counts(engine: str, counts: dict[str, int], expected: dict[str, int]) -> None:
    if counts.keys() != expected.keys():
        raise CountMismatch(
            f"config.yaml must list an expected count for each of: {', '.join(counts)}"
        )
    wrong = [
        f"{name}: loaded {count:,}, expected {expected[name]:,}"
        for name, count in counts.items()
        if count != expected[name]
    ]
    if wrong:
        raise CountMismatch(
            f"The counts in {engine} do not match the expected ones. "
            f"{engine} keeps its earlier data.\n  " + "\n  ".join(wrong)
        )
