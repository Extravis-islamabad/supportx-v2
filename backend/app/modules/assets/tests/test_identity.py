"""BID-007: an asset's hostname, MAC and IP are normalised one way, or refused with a code."""

import pytest

from app.modules.assets.domain import identity


@pytest.mark.parametrize(
    "raw",
    [
        "AA:BB:CC:DD:EE:0F",
        "aa-bb-cc-dd-ee-0f",
        "aabb.ccdd.ee0f",
        "AABBCCDDEE0F",
        " aa:bb:cc:dd:ee:0f ",
    ],
)
def test_every_common_mac_form_reads_the_same(raw: str) -> None:
    assert identity.mac_address(raw) == ("aa:bb:cc:dd:ee:0f", None)


@pytest.mark.parametrize(
    "raw",
    [
        "aa:bb:cc:dd:ee",  # too short
        "aa:bb:cc:dd:ee:ff:00",  # EUI-64, not kept
        "aa:bb-cc:dd:ee:ff",  # mixed separators
        "gg:bb:cc:dd:ee:ff",  # not hex
        "00:00:00:00:00:00",  # never a device
        "ff:ff:ff:ff:ff:ff",  # broadcast
        "aabb.ccdd",
    ],
)
def test_a_wrong_mac_is_refused(raw: str) -> None:
    assert identity.mac_address(raw) == (None, identity.INVALID_MAC)


@pytest.mark.parametrize(
    ("raw", "kept"),
    [
        ("10.0.4.17", "10.0.4.17"),
        (" 192.168.1.1 ", "192.168.1.1"),
        ("2001:0DB8:0000:0000:0000:0000:0000:0001", "2001:db8::1"),
        ("::1", "::1"),
    ],
)
def test_an_ip_is_one_host_address_as_text(raw: str, kept: str) -> None:
    assert identity.ip_address(raw) == (kept, None)


@pytest.mark.parametrize("raw", ["10.0.4", "10.0.4.256", "10.0.4.0/24", "laptop", "1.2.3.4.5"])
def test_a_wrong_ip_is_refused(raw: str) -> None:
    assert identity.ip_address(raw) == (None, identity.INVALID_IP)


@pytest.mark.parametrize(
    ("raw", "kept"),
    [
        ("NWB-LAP-0042", "nwb-lap-0042"),
        ("lap-42.corp.example.", "lap-42.corp.example"),
        ("a" * 63, "a" * 63),
        ("x." * 126 + "x", "x." * 126 + "x"),  # exactly 253 characters
    ],
)
def test_a_hostname_is_kept_lower_case(raw: str, kept: str) -> None:
    assert identity.hostname(raw) == (kept, None)


@pytest.mark.parametrize(
    "raw",
    [
        "-lead.example",
        "trail-.example",
        "under_score",
        "a" * 64,
        "two..dots",
        "sp ace",
        "x." * 127 + "x",  # 255 characters: past 253
    ],
)
def test_a_wrong_hostname_is_refused(raw: str) -> None:
    assert identity.hostname(raw) == (None, identity.INVALID_HOSTNAME)


@pytest.mark.parametrize("check", [identity.mac_address, identity.ip_address, identity.hostname])
@pytest.mark.parametrize("raw", [None, "", "   "])
def test_empty_clears(check: object, raw: object) -> None:
    assert check(raw) == (None, None)  # type: ignore[operator]  # check is one of the three
