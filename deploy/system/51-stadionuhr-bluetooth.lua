-- StadionUhr (deploy/bluetooth.sh, docs/SOUND.md "Bluetooth"): the Pi is a Bluetooth speaker for phones, nothing else.
-- WirePlumber 0.4 (Raspberry Pi OS Bookworm) loads this after its own 50-bluez-config.lua.

-- Only the A2DP sink role: a phone sends music; no headset or call profiles (HFP/HSP), no A2DP source.
bluez_monitor.properties["bluez5.roles"] = "[ a2dp_sink ]"
bluez_monitor.properties["bluez5.hfphsp-backend"] = "none"
-- The service user has no logged-in seat (it lingers, deploy/install.sh): run the Bluetooth monitor anyway.
bluez_monitor.properties["with-logind"] = false

-- The phone's stream is a playback stream to the default output (a sink input that the app can mute and ramp with
-- pactl), not an input device.
table.insert(bluez_monitor.rules, {
  matches = { { { "device.name", "matches", "bluez_card.*" } } },
  apply_properties = { ["bluez5.media-source-role"] = "playback" },
})
