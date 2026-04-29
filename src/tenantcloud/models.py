from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum, IntEnum
import re
from typing import Any, TypeVar


class LeaseStatus(IntEnum):
    ACTIVE = 0
    ARCHIVED = 11
    ENDED = 4
    EXPIRED = 2
    EXPIRES_IN = 13
    FUTURE = 1
    INSURANCE_PENDING = 12
    NOT_ACTIVE = 10
    PENDING = 9
    UNKNOWN = 255


class TransactionStatus(IntEnum):
    DUE = 0
    PAID = 1
    PARTIAL = 2
    PENDING = 3
    VOID = 9
    WITH_BALANCE = 10
    OVERDUE = 11
    WAIVE = 12
    UNKNOWN = 255

    def to_query_value(self) -> str:
        values = {
            TransactionStatus.DUE: "due",
            TransactionStatus.PAID: "paid",
            TransactionStatus.PARTIAL: "partial",
            TransactionStatus.PENDING: "pending",
            TransactionStatus.VOID: "void",
            TransactionStatus.WITH_BALANCE: "with_balance",
            TransactionStatus.OVERDUE: "overdue",
            TransactionStatus.WAIVE: "waive",
        }
        if self not in values:
            raise ValueError(f"Unsupported transaction status: {self!r}")
        return values[self]


class TransactionCategory(Enum):
    INCOME = "income"
    EXPENSE = "expense"
    REFUND = "refund"
    CREDITS = "credits"
    LIABILITY = "liability"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class Contact:
    id: int = 0
    email1: str = ""
    email2: str | None = None
    email3: str | None = None
    phone1: str = ""
    phone2: str | None = None
    phone3: str | None = None
    first_name: str = ""
    last_name: str = ""
    name: str = ""
    status: str | int | None = None

    @property
    def valid_emails(self) -> list[str]:
        return [email for value in (self.email1, self.email2, self.email3) if (email := _valid_email(value))]

    @property
    def emails(self) -> str:
        return "|".join(self.valid_emails)

    @property
    def valid_phones(self) -> list[str]:
        return [phone for value in (self.phone1, self.phone2, self.phone3) if (phone := _valid_phone(value))]

    @property
    def phones(self) -> str:
        return "|".join(self.valid_phones)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Contact:
        return cls(
            id=_to_int(data.get("id")),
            email1=str(data.get("email") or ""),
            email2=data.get("email_2"),
            email3=data.get("email_3"),
            phone1=str(data.get("phone") or ""),
            phone2=data.get("phone_2"),
            phone3=data.get("phone_3"),
            first_name=str(data.get("first_name") or data.get("firstName") or ""),
            last_name=str(data.get("last_name") or data.get("lastName") or ""),
            name=str(data.get("name") or ""),
            status=data.get("status"),
        )


@dataclass(slots=True)
class Property:
    id: int = 0
    name: str | None = None
    address1: str | None = None
    city_address: str | None = None
    status: str | None = None

    @property
    def address(self) -> str:
        return f"{self.address1 or ''} {self.city_address or ''}".strip()

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Property:
        return cls(
            id=_to_int(data.get("id")),
            name=data.get("name"),
            address1=data.get("address1"),
            city_address=data.get("cityAddress"),
            status=data.get("property_status"),
        )


@dataclass(slots=True)
class Unit:
    id: int = 0
    property_id: int = 0
    name: str = ""
    description: str | None = None
    price: Decimal = Decimal("0")
    is_rented: bool = False
    is_pet_allowed: bool = False
    is_furnished: bool = False
    is_utilities: bool = False

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Unit:
        return cls(
            id=_to_int(data.get("id")),
            property_id=_to_int(data.get("property_id")),
            name=str(data.get("name") or ""),
            description=data.get("description"),
            price=_to_decimal(data.get("price")),
            is_rented=bool(data.get("is_rented")),
            is_pet_allowed=bool(data.get("pets_allowed")),
            is_furnished=bool(data.get("is_furnished")),
            is_utilities=bool(data.get("is_utilities")),
        )


@dataclass(slots=True)
class Transaction:
    id: int = 0
    unit_id: int | None = None
    property_id: int | None = None
    payer_id: int | None = None
    detail: str | None = None
    is_recurring: bool = False
    created_at: datetime | None = None
    due_date: datetime | None = None
    amount: Decimal = Decimal("0")
    paid: Decimal = Decimal("0")
    balance: Decimal = Decimal("0")
    currency: str = ""
    paid_at: datetime | None = None
    category: TransactionCategory = TransactionCategory.UNKNOWN
    status: TransactionStatus = TransactionStatus.UNKNOWN

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Transaction:
        return cls(
            id=_to_int(data.get("id")),
            unit_id=_to_optional_int(data.get("unit_id")),
            property_id=_to_optional_int(data.get("property_id")),
            payer_id=_to_optional_int(data.get("user_payer_id")),
            detail=data.get("detail"),
            is_recurring=bool(data.get("is_recurring")),
            created_at=_to_datetime(data.get("created_at")),
            due_date=_to_datetime(data.get("date")),
            amount=_to_decimal(data.get("amount")),
            paid=_to_decimal(data.get("paid")),
            balance=_to_decimal(data.get("balance")),
            currency=str(data.get("currency") or ""),
            paid_at=_to_datetime(data.get("paid_at")),
            category=_to_enum(TransactionCategory, data.get("category"), TransactionCategory.UNKNOWN),
            status=_to_status(data.get("status")),
        )


@dataclass(slots=True)
class Lease:
    id: int = 0
    name: str | None = None
    creation_date: datetime | None = None
    start_date: datetime | None = None
    end_date: datetime | None = None
    move_out_date: datetime | None = None
    unit_id: int = 0
    tenant_id: int | None = None
    status: LeaseStatus = LeaseStatus.UNKNOWN

    @property
    def is_pending(self) -> bool:
        return self.status in {LeaseStatus.INSURANCE_PENDING, LeaseStatus.PENDING}

    @property
    def is_archived(self) -> bool:
        return self.status == LeaseStatus.ARCHIVED

    def is_active(self, reference_date: datetime | None = None) -> bool:
        if self.is_archived or self.status == LeaseStatus.NOT_ACTIVE:
            return False
        now = reference_date or datetime.now(timezone.utc)
        return self.status == LeaseStatus.ACTIVE and not self.is_future(now) and not self.is_past(now)

    def is_future(self, reference_date: datetime | None = None) -> bool:
        if self.is_archived or self.start_date is None:
            return False
        return _aware(self.start_date) > _aware(reference_date or datetime.now(timezone.utc))

    def is_past(self, reference_date: datetime | None = None) -> bool:
        if self.status in {LeaseStatus.EXPIRED, LeaseStatus.ARCHIVED, LeaseStatus.ENDED}:
            return True
        if self.start_date is None or self.end_date is None:
            return False
        now = _aware(reference_date or datetime.now(timezone.utc))
        return _aware(self.start_date) < now and _aware(self.end_date) < now

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Lease:
        return cls(
            id=_to_int(data.get("id")),
            name=data.get("name"),
            creation_date=_to_datetime(data.get("created_at")),
            start_date=_to_datetime(data.get("rent_from")),
            end_date=_to_datetime(data.get("rent_to")),
            move_out_date=_to_datetime(data.get("move_out_date")),
            unit_id=_to_int(data.get("unit_id")),
            tenant_id=_to_optional_int(data.get("user_client_id")),
            status=_to_int_enum(LeaseStatus, data.get("lease_status"), LeaseStatus.UNKNOWN),
        )


@dataclass(slots=True)
class UserInfo:
    id: int = 0
    sub_domain: str = ""
    email: str = ""
    first_name: str = ""
    last_name: str = ""
    address1: str = ""
    address2: str = ""
    city: str = ""
    state: str = ""
    zip: str = ""
    is_company: bool = False
    company: str = ""
    phone: str = ""
    fax: str = ""
    lang: str = ""
    is_vip: str = ""

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> UserInfo:
        return cls(
            id=_to_int(data.get("id")),
            sub_domain=str(data.get("subDomain") or data.get("sub_domain") or ""),
            email=str(data.get("email") or ""),
            first_name=str(data.get("firstName") or data.get("first_name") or ""),
            last_name=str(data.get("lastName") or data.get("last_name") or ""),
            address1=str(data.get("address1") or ""),
            address2=str(data.get("address2") or ""),
            city=str(data.get("city") or ""),
            state=str(data.get("state") or ""),
            zip=str(data.get("zip") or ""),
            is_company=bool(data.get("isCompany") or data.get("is_company")),
            company=str(data.get("company") or ""),
            phone=str(data.get("phone") or ""),
            fax=str(data.get("fax") or ""),
            lang=str(data.get("lang") or ""),
            is_vip=str(data.get("isVip") or data.get("is_vip") or ""),
        )


TEnum = TypeVar("TEnum", bound=Enum)
TIntEnum = TypeVar("TIntEnum", bound=IntEnum)


def _to_int(value: Any) -> int:
    if value in (None, ""):
        return 0
    return int(value)


def _to_optional_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


def _to_decimal(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value))


def _to_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    try:
        normalized = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        return _aware(dt)
    except ValueError:
        return None


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _to_enum(enum_type: type[TEnum], value: Any, default: TEnum) -> TEnum:
    if value in (None, ""):
        return default
    text = str(value).strip().lower()
    for member in enum_type:
        if member.name.lower() == text or str(member.value).lower() == text:
            return member
    return default


def _to_int_enum(enum_type: type[TIntEnum], value: Any, default: TIntEnum) -> TIntEnum:
    if value in (None, ""):
        return default
    try:
        return enum_type(int(value))
    except (ValueError, TypeError):
        text = str(value).strip().lower()
        for member in enum_type:
            if member.name.lower() == text:
                return member
        return default


def _to_status(value: Any) -> TransactionStatus:
    if isinstance(value, str) and not value.strip().isdigit():
        normalized = value.strip().lower()
        for status in TransactionStatus:
            if status == TransactionStatus.UNKNOWN:
                continue
            if status.name.lower() == normalized or status.to_query_value() == normalized:
                return status
        return TransactionStatus.UNKNOWN
    return _to_int_enum(TransactionStatus, value, TransactionStatus.UNKNOWN)


_EMAIL_RE = re.compile(
    r"""(?:[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*|"(?:[\x01-\x08\x0b\x0c\x0e-\x1f\x21\x23-\x5b\x5d-\x7f]|\\[\x01-\x09\x0b\x0c\x0e-\x7f])*")@(?:(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]*[a-z0-9])?|\[(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.){3}(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?|[a-z0-9-]*[a-z0-9]:(?:[\x01-\x08\x0b\x0c\x0e-\x1f\x21-\x5a\x53-\x7f]|\\[\x01-\x09\x0b\x0c\x0e-\x7f])+)\])""",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(r"(?:\+)?(?:\d[-\s()]?){8,15}", re.IGNORECASE)


def _valid_email(value: str | None) -> str | None:
    if not value or not value.strip():
        return None
    match = _EMAIL_RE.search(value)
    return match.group(0) if match else None


def _valid_phone(value: str | None) -> str | None:
    if not value or not value.strip():
        return None
    digits = "".join(ch for ch in value if ch.isdigit())
    if 8 <= len(digits) <= 15:
        return digits
    if _PHONE_RE.search(value):
        return digits
    return None
