"""The one saved total of everything this project has paid, and the hard stop at the limit.

Before a call, its highest possible cost is reserved. The real cost replaces the reservation
afterwards. A reservation that never got a real cost, for example after a crash, keeps counting
at its highest cost, because the call may have been billed.

Every saved answer or verdict that was paid for holds its cost as `paid_usd`. If those add up to
more than this total, the total is wrong, and no paid call is made.
"""

import fcntl
import json
import os
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import IO, Any

from src.arms.arm import Tokens
from src.config import ROOT, SpendingConfig
from src.freeze import FreezeBroken, check_frozen

# Not in git: switching to another branch must not bring back an older total.
SAVED = ROOT / "results/spending.jsonl"


class Part(StrEnum):
    """What the money is for."""

    TUNING = "tuning"
    VECTOR_CHECK = "vector check"  # with a higher result limit. Not a tuning round
    DEVELOPMENT_JUDGE = "judge, development"
    TEST_RUN = "test run"
    TEST_WITHOUT_TEMPLATES = "test, no templates"  # the extra multi-hop test
    TEST_JUDGE = "judge, test"


AFTER_THE_FREEZE = (Part.TEST_RUN, Part.TEST_WITHOUT_TEMPLATES, Part.TEST_JUDGE)


class PaidCallsStopped(Exception):
    """No more paid calls now. The message is for the owner. Saved answers stay."""


class SpendingLimitReached(PaidCallsStopped):
    pass


class SpendingRecordIncomplete(PaidCallsStopped):
    pass


@dataclass
class Reservation:
    part: Part
    model: str
    batch: bool
    calls: int
    highest: Decimal
    paid: Decimal | None = None  # None: the real cost is not known


@dataclass(frozen=True)
class Answered:
    """One finished answer of an arm, which can take several calls."""

    part: Part
    model: str
    usd: Decimal


def cost(config: SpendingConfig, model: str, tokens: Tokens, batch: bool = False) -> Decimal:
    """In dollars. Thinking tokens are part of `tokens.output`, as in the API's own count."""
    price = config.prices.get(model)
    if price is None:
        raise ValueError(f"config.yaml has no price for {model}, so its cost cannot be limited.")
    usd = (tokens.input * price.input + tokens.output * price.output) / 1_000_000
    if price.long_prompt_over is not None and tokens.input > price.long_prompt_over:
        usd *= price.long_prompt_times
    return usd * config.batch_price_times if batch else usd


class Spending:
    """Several programs can use the same file at once. Each sees what the others spend.

    The saved answers are the other .jsonl files in the same folder and the folders in it.
    """

    def __init__(self, path: Path, config: SpendingConfig) -> None:
        self.config = config
        self._path = path
        self._read_to = 0  # how much of the file is in the fields below
        self._reservations: dict[str, Reservation] = {}
        self._answered: list[Answered] = []
        self._spent = Decimal(0)
        self._checked = False
        self._freeze_checked = False
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._up_to_date():
            pass

    def spent(self, part: Part | None = None) -> Decimal:
        """Real costs, plus the highest cost of the calls whose real cost is not known."""
        with self._up_to_date():
            if part is None:
                return self._spent
            return sum((_counted(r) for r in self._reservations.values() if r.part == part), Decimal(0))

    def held(self) -> Decimal:
        """The share of `spent` that is only a highest cost."""
        with self._up_to_date():
            open_ = (r.highest for r in self._reservations.values() if r.paid is None)
            return sum(open_, Decimal(0))

    def reservations(self) -> list[Reservation]:
        with self._up_to_date():
            return list(self._reservations.values())

    def answers(self) -> list[Answered]:
        with self._up_to_date():
            return list(self._answered)

    def left(self) -> Decimal:
        return self.config.max_spend_usd - self.spent()

    def reserve(
        self, part: Part, model: str, highest: Sequence[Tokens], batch: bool = False
    ) -> str:
        """Set aside the highest cost of one call, or of every call in a batch.

        Send nothing before this returns. Keep the ID with a batch, to settle it later.
        """
        if not self._checked:
            self.check_record()
            self._checked = True
        if part in AFTER_THE_FREEZE and not self._freeze_checked:
            try:
                check_frozen()
            except FreezeBroken as error:
                raise PaidCallsStopped(str(error)) from error
            self._freeze_checked = True
        usd = sum((cost(self.config, model, tokens, batch) for tokens in highest), Decimal(0))
        with self._up_to_date() as file:
            left = self.config.max_spend_usd - self._spent
            if usd > left:
                raise SpendingLimitReached(
                    f"The spending limit of ${self.config.max_spend_usd:.2f} stops this {part} "
                    f"call. It could cost up to {dollars(usd)}, and {dollars(left)} is left."
                )
            reservation_id = uuid.uuid4().hex
            self._write(
                file,
                event="reserved",
                id=reservation_id,
                part=part,
                model=model,
                batch=batch,
                calls=len(highest),
                highest_usd=_plain(usd),
            )
        return reservation_id

    def settle(self, reservation_id: str, billed: Sequence[Tokens]) -> Decimal:
        """Replace a reservation with the real cost of the calls that were billed, if any.

        Settling it again changes nothing.
        """
        with self._up_to_date() as file:
            reservation = self._reservations.get(reservation_id)
            if reservation is None:
                raise SpendingRecordIncomplete(
                    "The spending record does not hold a call that was sent, so it is missing or "
                    f"incomplete. Restore this file from a backup: {self._path}"
                )
            if reservation.paid is not None:
                return reservation.paid
            each = (
                cost(self.config, reservation.model, tokens, reservation.batch) for tokens in billed
            )
            usd = sum(each, Decimal(0))
            self._write(
                file,
                event="paid",
                id=reservation_id,
                usd=_plain(usd),
                calls=len(billed),
                input_tokens=sum(tokens.input for tokens in billed),
                output_tokens=sum(tokens.output for tokens in billed),
            )
        return usd

    def check_record(self) -> None:
        """Compare the total with what the saved answers cost."""
        answers = self._cost_of_saved_answers()  # first, because another program may be adding some
        total = self.spent()
        if answers > total:
            raise SpendingRecordIncomplete(
                f"No paid call is made, because the spending record is missing or incomplete. "
                f"The saved answers in {self._path.parent} cost {dollars(answers)}, but the record "
                f"holds only {dollars(total)}. Restore this file from a backup: {self._path}"
            )

    def _cost_of_saved_answers(self) -> Decimal:
        lines: set[bytes] = set()  # so that a copy of a file does not count twice
        for path in self._path.parent.rglob("*.jsonl"):
            if path != self._path:
                content = path.read_bytes()
                lines.update(content[: content.rfind(b"\n") + 1].splitlines())
        return sum((Decimal(json.loads(line).get("paid_usd", "0")) for line in lines), Decimal(0))

    def record_answer(self, part: Part, model: str, usd: Decimal) -> None:
        """An arm finished an answer, for this much in all. Only for estimates."""
        with self._up_to_date() as file:
            self._write(file, event="answered", part=part, model=model, usd=_plain(usd))

    @contextmanager
    def _up_to_date(self) -> Iterator[IO[bytes]]:
        """Hold the file for this program alone, after reading what others added to it."""
        with self._path.open("a+b") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            self._read_new_lines(file)
            yield file

    def _read_new_lines(self, file: IO[bytes]) -> None:
        size = file.seek(0, os.SEEK_END)
        if size < self._read_to:
            raise ValueError(f"The spending record is shorter than before: {self._path}")
        file.seek(self._read_to)
        new = file.read()
        whole = new.rfind(b"\n") + 1
        if whole < len(new):  # a crash while writing left half a line
            file.truncate(self._read_to + whole)
        for line in new[:whole].splitlines():
            self._add(line)
        self._read_to += whole

    def _write(self, file: IO[bytes], **entry: Any) -> None:
        time = datetime.now(UTC).isoformat(timespec="seconds")
        line = json.dumps({"time": time, **entry}).encode() + b"\n"
        file.write(line)
        file.flush()
        os.fsync(file.fileno())
        self._add(line)
        self._read_to += len(line)

    def _add(self, line: bytes) -> None:
        try:
            entry = json.loads(line)
            match entry["event"]:
                case "reserved":
                    reservation = Reservation(
                        part=Part(entry["part"]),
                        model=entry["model"],
                        batch=entry["batch"],
                        calls=entry["calls"],
                        highest=Decimal(entry["highest_usd"]),
                    )
                    self._reservations[entry["id"]] = reservation
                    self._spent += reservation.highest
                case "paid":
                    reservation = self._reservations[entry["id"]]
                    self._spent -= _counted(reservation)
                    reservation.paid, reservation.calls = Decimal(entry["usd"]), entry["calls"]
                    self._spent += reservation.paid
                case "answered":
                    self._answered.append(Answered(Part(entry["part"]), entry["model"], Decimal(entry["usd"])))
                case other:
                    raise ValueError(f"unknown event {other}")
        except (ValueError, KeyError, TypeError, ArithmeticError) as error:
            number = len(self._path.read_bytes()[: self._read_to].splitlines()) + 1
            raise ValueError(
                f"Cannot read the spending record, so no paid call is safe: {self._path}, "
                f"line {number} or later ({error})"
            ) from error


def dollars(usd: Decimal) -> str:
    """Cents, or more digits for amounts that cents would hide."""
    return f"${usd:.2f}" if usd == round(usd, 2) else f"${usd:.6f}"


def _counted(reservation: Reservation) -> Decimal:
    return reservation.highest if reservation.paid is None else reservation.paid


def _plain(usd: Decimal) -> str:
    return format(usd.normalize(), "f")
