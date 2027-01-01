"""Secrets that were reaching a chat unmasked: tokens, SECRET/TOKEN variables, "password for staging: ...".
Recognizer level (no models): the value is found, the variable name stays readable, safe values are left."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1] / "privacy-engine"
for p in (ROOT / "detection", ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import detect  # noqa: E402


def secrets(text):
    out = []
    for r in detect.REGISTRY:
        if getattr(r, "entity", "") == "SECRET" or type(r).__name__ == "RegexRecognizer":
            try:
                out += [d.value for d in r.find(text, text) if d.type == "SECRET"]
            except Exception:
                pass
    return out


def test_github_token_is_found():
    tok = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    assert tok in secrets("GITHUB_TOKEN=" + tok)
    assert tok in secrets("the token is " + tok + " ok")


def test_variables_named_secret_or_token_are_masked_but_the_name_stays():
    assert secrets("JWT_SECRET=supersecretvalue123") == ["supersecretvalue123"]
    assert secrets("API_KEY = 'abcd1234efgh'") == ["abcd1234efgh"]
    assert secrets('SECRET_TOKEN: "xK29-pLm3-QQ88"') == ["xK29-pLm3-QQ88"]


def test_password_for_a_service_is_masked():
    assert secrets("Staging Password: Staging@2026") == ["Staging@2026"]
    assert secrets("password for staging: Staging@2026") == ["Staging@2026"]
    assert secrets("كلمة السر: Abc@12345") == ["Abc@12345"]


def test_safe_values_are_left_alone():
    assert secrets("password: [[SECRET_AB12CD34EF56]]") == []
    assert secrets("token = os.environ['X']") == []
    assert secrets("SECRET_KEY=abc") == []              # too short to be a real secret
    assert secrets("my password is nice") == []
    assert secrets("password = getpass()") == []
