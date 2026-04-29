from decimal import Decimal

from tenantcloud.models import Contact, Transaction, TransactionCategory, TransactionStatus, Unit


def test_contact_valid_email_and_phone_extraction() -> None:
    contact = Contact(email1="Name <a@example.com>", email2="", phone1="+1 (555) 123-4567")

    assert contact.valid_emails == ["a@example.com"]
    assert contact.emails == "a@example.com"
    assert contact.valid_phones == ["15551234567"]


def test_transaction_parses_tenantcloud_types() -> None:
    tx = Transaction.from_api(
        {
            "id": "42",
            "unit_id": "",
            "property_id": "9",
            "amount": "99.50",
            "paid": 0,
            "balance": "99.50",
            "date": "1/15/2024",
            "paid_at": None,
            "category": "income",
            "status": "Paid",
        }
    )

    assert tx.id == 42
    assert tx.unit_id is None
    assert tx.property_id == 9
    assert tx.amount == Decimal("99.50")
    assert tx.due_date is not None
    assert tx.due_date.month == 1
    assert tx.category == TransactionCategory.INCOME
    assert tx.status == TransactionStatus.PAID


def test_unit_parses_numeric_price() -> None:
    unit = Unit.from_api({"id": 1, "property_id": "2", "price": 1200.25, "is_rented": True})

    assert unit.property_id == 2
    assert unit.price == Decimal("1200.25")
    assert unit.is_rented is True


def test_unknown_transaction_status_does_not_crash() -> None:
    tx = Transaction.from_api({"id": 1, "status": "surprise", "amount": 0, "paid": 0, "balance": 0})

    assert tx.status == TransactionStatus.UNKNOWN
