"""Validators: known-good and known-bad values, plus generator self-consistency."""

from __future__ import annotations

import pytest

from mizan_synth import validators as v
from mizan_synth.gen import TEST_CARD_NUMBERS, Gen


@pytest.mark.parametrize("value", ["1751534981", "1081062968", "1000000008", "2000000006", "2123456788"])
def test_saudi_id_good(value):
    assert v.saudi_id_ok(value)


@pytest.mark.parametrize(
    "value",
    [
        "1751534982",  # wrong check digit
        "3000000004",  # must start with 1 or 2
        "175153498",  # 9 digits
        "17515349811",  # 11 digits
        "17515349a1",  # non-digit
        "",
        "١٧٥١٥٣٤٩٨١",  # Arabic-Indic digits are not accepted raw
    ],
)
def test_saudi_id_bad(value):
    assert not v.saudi_id_ok(value)


def test_nid_vs_iqama():
    assert v.is_national_id("1000000008") and not v.is_iqama("1000000008")
    assert v.is_iqama("2000000006") and not v.is_national_id("2000000006")


@pytest.mark.parametrize("value", ["SA0380000000608010167519", "SA4420000001234567891234"])
def test_iban_good(value):
    assert v.iban_mod97_ok(value)
    assert v.saudi_iban_ok(value)


@pytest.mark.parametrize(
    "value",
    [
        "SA0380000000608010167518",  # one digit changed
        "SA0480000000608010167519",  # check digits changed
        "SA038000000060801016751",  # 23 chars
        "GB82WEST12345698765432",  # valid IBAN, but not Saudi
        "SA0399000000608010167519",  # unknown bank code (and bad checksum)
    ],
)
def test_iban_bad(value):
    assert not v.saudi_iban_ok(value)


def test_iban_spaces_accepted():
    assert v.saudi_iban_ok("SA03 8000 0000 6080 1016 7519")


@pytest.mark.parametrize("value", ["0551234567", "0501234567", "+966551234567"])
def test_mobile_good(value):
    assert v.saudi_mobile_ok(value)


@pytest.mark.parametrize("value", ["551234567", "966551234567", "0112345678", "+96655123456", "05512345678", "0651234567"])
def test_mobile_bad(value):
    assert not v.saudi_mobile_ok(value)


@pytest.mark.parametrize(
    ("raw", "norm"),
    [
        ("+966551234567", "0551234567"),
        ("966551234567", "0551234567"),
        ("00966 55 123 4567", "0551234567"),
        ("551234567", "0551234567"),
        ("055-123-4567", "0551234567"),
        ("0112345678", None),
    ],
)
def test_mobile_normalize(raw, norm):
    assert v.normalize_saudi_mobile(raw) == norm


@pytest.mark.parametrize("value", ["300000000000003", "310122393500003", "399999999999993"])
def test_vat_good(value):
    assert v.vat_ok(value)


@pytest.mark.parametrize("value", ["300000000000004", "200000000000003", "30000000000003", "3000000000000030"])
def test_vat_bad(value):
    assert not v.vat_ok(value)


def test_cr():
    assert v.cr_ok("1010123456") and v.cr_ok("4030987654")
    assert not v.cr_ok("101012345") and not v.cr_ok("9010123456") and not v.cr_ok("10101234AB")


def test_short_address():
    assert v.short_address_ok("RRRA1234")
    for bad in ("RRR1234", "rrra1234", "RRRA123", "RR1A1234", "RRRA12345"):
        assert not v.short_address_ok(bad)


def test_cards():
    for pan, _ in TEST_CARD_NUMBERS:
        assert v.card_number_ok(pan), pan
    assert not v.card_number_ok("4242424242424241")
    assert not v.card_number_ok("424242424242")  # too short


def test_hijri():
    assert v.hijri_date_ok("1447-04-29")
    assert not v.hijri_date_ok("1447-13-01") and not v.hijri_date_ok("2026-10-31") and not v.hijri_date_ok("29/04/1447")


def test_luhn_check_digit_roundtrip():
    g = Gen(1, "t")
    for _ in range(2000):
        partial = g.digits(g.rng.randint(1, 18))
        assert v.luhn_checksum_ok(partial + v.luhn_check_digit(partial))


def test_generators_produce_valid_values():
    g = Gen(42, "validators")
    for _ in range(500):
        assert v.is_national_id(g.national_id())
        assert v.is_iqama(g.iqama())
        assert v.saudi_iban_ok(g.iban())
        assert v.saudi_mobile_ok(g.mobile())
        assert v.vat_ok(g.vat())
        assert v.cr_ok(g.cr())
        assert v.short_address_ok(g.address().short_address)
        assert v.card_number_ok(g.test_card()[0])
        assert v.luhn_checksum_ok(g.imei())
        p = g.person()
        assert v.saudi_mobile_ok(p.mobile_intl)
        assert (v.is_national_id if p.is_saudi else v.is_iqama)(p.id_number)
        assert "@" in p.email and p.email.split("@")[1].endswith(("example", ".com", ".net", ".org"))


def test_gen_is_deterministic():
    a, b = Gen(42, "x", 1), Gen(42, "x", 1)
    assert [a.person().full_ar for _ in range(50)] == [b.person().full_ar for _ in range(50)]
    c = Gen(43, "x", 1)
    assert [Gen(42, "x", 1).national_id() for _ in range(5)] != [c.national_id() for _ in range(5)]


def test_ids_unique_per_stream():
    g = Gen(42, "uniq")
    ids = [g.national_id() for _ in range(5000)]
    assert len(set(ids)) == len(ids)


def test_phone_any():
    for good in ("0551234567", "+966551234567", "966551234567", "0112345678", "966116615848", "+966138765432"):
        assert v.saudi_phone_ok(good), good
    for bad in ("12345", "0812345678", "96655123", "abc"):
        assert not v.saudi_phone_ok(bad), bad
