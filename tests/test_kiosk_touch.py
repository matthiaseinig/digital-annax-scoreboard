"""deploy/kiosk-touch.py (the rc.xml touch mapping of deploy/kiosk.sh) and `kiosk.sh --remove`."""

import os
import subprocess
import sys
import xml.dom.minidom
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOUCH = ROOT / "deploy" / "kiosk-touch.py"
KIOSK = ROOT / "deploy" / "kiosk.sh"

SYSTEM_RC = '<?xml version="1.0"?>\n<labwc_config>\n  <theme><name>PiXtrix</name></theme>\n  <keyboard><default/></keyboard>\n</labwc_config>\n'


def run(*args, env=None):
    e = {**os.environ, "KIOSK_SYSTEM_RC": "/nonexistent/rc.xml", **(env or {})}
    p = subprocess.run([sys.executable, str(TOUCH), *map(str, args)], capture_output=True, text=True, env=e, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout


def parses(text):
    xml.dom.minidom.parseString(text.encode())


def test_new_file_starts_minimal(tmp_path):
    rc = tmp_path / "labwc" / "rc.xml"
    assert "written" in run("install", rc, "DSI-1")
    text = rc.read_text()
    parses(text)
    assert '<touch mapToOutput="DSI-1"/>' in text and "deviceName" not in text


def test_new_file_starts_from_the_system_rc_xml(tmp_path):
    sysrc = tmp_path / "sys.xml"
    sysrc.write_text(SYSTEM_RC)
    rc = tmp_path / "u" / "rc.xml"
    out = run("install", rc, "DSI-1", env={"KIOSK_SYSTEM_RC": str(sysrc)})
    assert "copy of the system rc.xml" in out
    text = rc.read_text()
    parses(text)
    assert "<theme><name>PiXtrix</name></theme>" in text and "<keyboard>" in text and 'mapToOutput="DSI-1"' in text


def test_single_line_file_is_merged_and_stays_valid(tmp_path):
    rc = tmp_path / "rc.xml"
    rc.write_text("<labwc_config><mouse><default/></mouse></labwc_config>")
    run("install", rc, "DSI-1")
    text = rc.read_text()
    parses(text)
    assert "<mouse><default/></mouse>" in text and text.index("<touch") < text.index("</labwc_config>")


def test_second_run_changes_nothing(tmp_path):
    rc = tmp_path / "rc.xml"
    rc.write_text(SYSTEM_RC)
    run("install", rc, "DSI-1")
    first = rc.read_text()
    assert "up to date" in run("install", rc, "DSI-1")
    assert rc.read_text() == first and first.count("<touch") == 1


def test_old_block_with_device_name_is_upgraded(tmp_path):
    rc = tmp_path / "rc.xml"
    rc.write_text('<labwc_config>\n  <core/>\n'
                  '  <!-- >>> stadionuhr touch mapping (managed by deploy/kiosk.sh) >>> -->\n'
                  '  <touch deviceName="" mapToOutput="DSI-1"/>\n'
                  '  <!-- <<< stadionuhr touch mapping <<< -->\n</labwc_config>\n')
    run("install", rc, "DSI-2")
    text = rc.read_text()
    parses(text)
    assert "deviceName" not in text and text.count("<touch") == 1 and 'mapToOutput="DSI-2"' in text and "<core/>" in text


def test_own_touch_element_is_never_changed(tmp_path):
    rc = tmp_path / "rc.xml"
    original = '<labwc_config><touch deviceName="x" mapToOutput="HDMI-A-1"/></labwc_config>'
    rc.write_text(original)
    assert "already has its own <touch>" in run("install", rc, "DSI-1")
    assert rc.read_text() == original


def test_invalid_xml_is_left_untouched_with_a_hint(tmp_path):
    rc = tmp_path / "rc.xml"
    original = "<labwc_config><core></labwc_config>"
    rc.write_text(original)
    assert "be valid XML" in run("install", rc, "DSI-1")
    assert rc.read_text() == original


def test_output_name_is_checked(tmp_path):
    rc = tmp_path / "rc.xml"
    assert "not a plain output name" in run("install", rc, 'X"/><evil/>')
    assert not rc.exists()


def test_remove_takes_only_our_block_out(tmp_path):
    rc = tmp_path / "rc.xml"
    rc.write_text(SYSTEM_RC)
    run("install", rc, "DSI-1")
    assert "removed" in run("remove", rc)
    assert rc.read_text() == SYSTEM_RC
    assert "No touch mapping" in run("remove", rc)


def test_kiosk_sh_remove_removes_the_touch_block(tmp_path):
    home = tmp_path / "home"
    (home / ".config" / "labwc").mkdir(parents=True)
    rc = home / ".config" / "labwc" / "rc.xml"
    rc.write_text(SYSTEM_RC)
    run("install", rc, "DSI-1")
    assert "<touch" in rc.read_text()
    p = subprocess.run(["bash", str(KIOSK), "--remove"], env={**os.environ, "HOME": str(home)}, capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert rc.read_text() == SYSTEM_RC and "Kiosk autostart removed" in p.stdout


def test_unreadable_or_unwritable_rc_xml_never_fails(tmp_path):
    latin = tmp_path / "a" / "rc.xml"
    latin.parent.mkdir()
    latin.write_bytes(b'<?xml version="1.0"?>\n<labwc_config><!-- K\xf6nig --></labwc_config>\n')
    assert "not changed" in run("install", latin, "DSI-1")
    assert latin.read_bytes().endswith(b"</labwc_config>\n")            # never replaced by a system copy
    folder = tmp_path / "b" / "rc.xml"
    folder.mkdir(parents=True)
    assert "not changed" in run("install", folder, "DSI-1")
    locked = tmp_path / "c"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        assert "not changed" in run("install", locked / "labwc" / "rc.xml", "DSI-1")
    finally:
        locked.chmod(0o700)


def test_commented_touch_and_touchscreen_tags_do_not_block(tmp_path):
    rc = tmp_path / "rc.xml"
    rc.write_text('<?xml version="1.0"?>\n<labwc_config>\n  <!-- <touch deviceName="x"/> -->\n  <touchscreen/>\n</labwc_config>\n')
    assert "written" in run("install", rc, "DSI-1")
    assert 'mapToOutput="DSI-1"' in rc.read_text()


def test_symlink_and_mode_are_kept(tmp_path):
    target = tmp_path / "dotfiles" / "rc.xml"
    target.parent.mkdir()
    target.write_text(SYSTEM_RC)
    target.chmod(0o644)
    link = tmp_path / "labwc" / "rc.xml"
    link.parent.mkdir()
    link.symlink_to(target)
    assert "written" in run("install", link, "DSI-1")
    assert link.is_symlink() and 'mapToOutput="DSI-1"' in target.read_text()
    assert target.stat().st_mode & 0o777 == 0o644


def test_openbox_config_root_is_accepted(tmp_path):
    rc = tmp_path / "rc.xml"
    rc.write_text('<?xml version="1.0"?>\n<openbox_config xmlns="http://openbox.org/3.4/rc"><theme/></openbox_config>\n')
    assert "written" in run("install", rc, "DSI-1")
    text = rc.read_text()
    parses(text)
    assert text.index("mapToOutput") < text.index("</openbox_config>")


def test_pi_os_mouse_emulation_is_switched_off(tmp_path):
    rc = tmp_path / "rc.xml"
    rc.write_text('<?xml version="1.0"?>\n<labwc_config>\n\t<touch deviceName="10-005d Goodix Capacitive TouchScreen" '
                  'mapToOutput="DSI-1" mouseEmulation="yes"/>\n</labwc_config>\n')
    assert "mouseEmulation switched off" in run("install", rc, "DSI-1")
    text = rc.read_text()
    parses(text)
    assert 'mouseEmulation="no"' in text and 'deviceName="10-005d Goodix Capacitive TouchScreen"' in text
    assert "up to date" not in run("install", rc, "DSI-1") and rc.read_text() == text      # second run: unchanged
