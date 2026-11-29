"""The browser QR encoder (web/panel/qr.js, used for the Wi-Fi QR on the emergency sheet) must produce exactly the
symbol segno produces for the same version, mask and error level. Runs the module in node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import segno

QR_JS = Path(__file__).resolve().parents[1] / "stadionuhr" / "web" / "panel" / "qr.js"
NODE = shutil.which("node")

CASES = [
    "WIFI:T:WPA;S:Eishalle;P:geheim123;;",
    "WIFI:T:WPA;S:Eis\\;halle \\\"Süd\\\";P:pa\\:ss\\,wort\\\\;;",
    "WIFI:T:nopass;S:Gast;;",
    "http://stadionuhr.local:8080/o/" + "A" * 32,
    "x",
    "Ü" * 60,                      # UTF-8, version 7+ (version bits)
    "y" * 230,                     # version 10+ (16-bit count), several blocks
    "z" * 600,                     # many blocks of two lengths
]


def run_node(script: str) -> list:
    out = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.fixture(autouse=True)
def spec_padding(monkeypatch):
    """segno adds 8 zero bits when the stream already ends on a codeword boundary (``8 - length % 8``); ISO/IEC 18004
    7.4.10 adds none, as qr.js does. Both symbols decode the same (the terminator ends the data); for an exact
    module-by-module comparison segno follows the spec here."""
    import segno.encoder as enc

    def write_padding_bits(buff, version, length):
        buff.extend([0] * ((8 - length % 8) % 8))

    monkeypatch.setattr(enc, "write_padding_bits", write_padding_bits)


def segno_matrix(text, version, mask):
    q = segno.make(text.encode(), error="m", mode="byte", version=version, mask=mask, boost_error=False)
    return [[bool(v) for v in row] for row in q.matrix]


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_matrix_matches_segno_for_every_mask_and_the_chosen_one():
    script = f"""
import {{encode, wifiPayload, toSvg}} from {json.dumps(QR_JS.as_uri())};
const cases = {json.dumps(CASES)};
const out = [];
for (const text of cases) {{
  const auto = encode(text, {{ecl: 'M'}});
  out.push({{text, mask: auto.mask, version: auto.version, m: auto.modules}});
  for (let k = 0; k < 8; k++) out.push({{text, mask: k, version: auto.version, m: encode(text, {{ecl: 'M', mask: k}}).modules}});
}}
out.push({{wifi: [wifiPayload('Eis;halle "Süd"', 'pa:ss,wort\\\\'), wifiPayload('Gast', '')]}});
out.push({{svg: toSvg(encode('x')).slice(0, 4)}});
console.log(JSON.stringify(out));
"""
    res = run_node(script)
    *qrs, wifi, svg = res
    assert svg["svg"] == "<svg"
    assert wifi["wifi"] == [CASES[1], CASES[2]]
    for r in qrs:
        expect = segno.make(r["text"].encode(), error="m", mode="byte", boost_error=False, micro=False)
        assert r["version"] == expect.version, r["text"][:20]      # smallest version that fits, as segno
        assert r["m"] == segno_matrix(r["text"], r["version"], r["mask"]), (r["text"][:20], r["mask"])
