import sys, pathlib, base64, json
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "privacy-engine" / "detection"))

from generic_detectors import GENERIC_RECOGNIZERS
from merge import merge_detections


def run(text):
    found = []
    for r in GENERIC_RECOGNIZERS:
        found += r.find(text, text)
    return [(d.type, d.value) for d in merge_detections(found, text)]


def b64(obj):
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()


def test_pem_full_block_is_one_secret():
    key = ("-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA1234\nabcd==\n"
           "-----END RSA PRIVATE KEY-----")
    assert run(f"key:\n{key}\nthanks") == [("SECRET", key)]


def test_pem_truncated_still_caught():
    out = run("-----BEGIN PRIVATE KEY-----\nMIIE")
    assert out and out[0][0] == "SECRET"


def test_jwt():
    tok = f"{b64({'alg': 'HS256', 'typ': 'JWT'})}.{b64({'sub': '123'})}.abcDEF123_-"
    assert run(f"Authorization: Bearer {tok} ok") == [("SECRET", tok)]


def test_connection_strings():
    pg = "postgres://admin:S3cret@db.internal:5432/app"
    mg = "mongodb+srv://u:p%40ss@cluster0.x.mongodb.net/db"
    assert run(f"conn={pg} ok") == [("SECRET", pg)]
    assert run(f"uri {mg}") == [("SECRET", mg)]


def test_ado_connection_string():
    s = "Server=db1;Database=app;User Id=sa;Password=Pa55w0rd;"
    assert run(s) == [("SECRET", s)]


def test_https_with_credentials_is_secret_not_url():
    u = "https://user:pw@host.com/x"
    assert run(u) == [("SECRET", u)]


def test_plain_url_and_trailing_punctuation():
    assert run("زور https://example.com/path. وبعدين") == [("URL", "https://example.com/path")]
    assert run("شوف www.example.com/a?b=1،") == [("URL", "www.example.com/a?b=1")]


def test_ipv4():
    assert run("السيرفر 192.168.1.10 شغال") == [("IP", "192.168.1.10")]
    assert run("999.1.1.1") == []
    assert run("1.2.3") == []
    assert run("01.1.1.1") == []


def test_ipv6():
    assert run("addr 2001:db8::1 ok") == [("IP", "2001:db8::1")]
    assert run("addr 2001:db8::1.") == [("IP", "2001:db8::1")]
    assert run("الساعة 12:30:45") == []
    assert run("std::string") == []