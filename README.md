# Keyglow

Controls the lighting on Drop ALT v1 and AULA F75 keyboards, supported mice and PC components.

Part of the blossqt suite: [Hanami](https://github.com/blossqt/hanami) installs and updates it.

A Kawazu cherry blossom in pixel art moves gently in the window's bottom corner, under its contents,
while the window is the one in use and the PC is on mains power. Hanami's `build/blossoms` makes its
drawings (`app/keyglow/ui/blossom.bloom`).

The lighting previews are drawn only while they are in sight. On battery the keyboard's moves at half the
rate and a theme's only under the pointer, and both hold still behind another window. The devices' own
lighting is not affected.

## AULA F75

Use a USB data cable in wired mode or connect the F75 with its 2.4 GHz receiver.
Choose an effect and adjust brightness and speed where available. If brightness is zero,
raise it to see the effect. The preview shows a sample of the colours. **Apply lighting**
saves changes to the keyboard and checks the result. **Reload** discards edits and reads
the keyboard again. No firmware installation is required.

- **USB** checks the F75, F75 Wired and F75 KR model signatures. To edit per-key colours,
  choose a colour and select keys on the 80-key diagram. This requires a readable layout.
- **2.4 GHz** checks the receiver interface and its lighting reply. The receiver ID is shared
  by several keyboards. Confirm the paired keyboard is an F75 before applying changes.
  Connect only one compatible receiver. USB takes priority when both are connected.
  If the receiver cannot return its colour table, Keyglow keeps the stored colours.
  Per-key editing requires USB.

Bluetooth, key remapping and RGB Sync for the F75 are not supported.
The wireless settings read was verified on a physical receiver. Saving and the wired
connection still need physical keyboard testing.

Protocol references: [F75 Studio](https://github.com/releasium/f75-studio/blob/main/docs/protocol/aula-f75.md)
and [Open F75](https://github.com/phantranthienan/open-f75/blob/main/docs/reverse-engineering/report.md).
Lighting reports were compared with [recorded USB traffic](https://github.com/Godera3/peripheral-toolkit/tree/main/keyboard).

## Drop ALT v1

Drop's own firmware has no way for a program to change the lights, so Keyglow puts its own
firmware on the keyboard once (Settings → Set up, then Fn+B or the reset button underneath). The
firmware the keyboard had is read off it first and kept in `%APPDATA%\Keyglow`, and Keyglow can
write it back.

- `firmware/keyglow/` is a QMK keymap for `massdrop/alt`: Drop's default layout, one RGB matrix
  effect that draws the keys and the edge, and a raw HID channel the app talks over. The lighting
  lives in the chip's SmartEEPROM.
- QMK dropped the ALT v1 after 0.26.x, so the firmware is built against QMK 0.26.11.
- Flashing uses Drop's [mdloader](https://github.com/Massdrop/mdloader), built from source.

On the keyboard: Fn+W and Fn+S change the brightness, and Fn+Z goes through all lights, keys only,
base only and off.

## Devices and RGB Sync

The Drop ALT, memory and motherboard pages each have an RGB Sync switch. RGB Sync is one lighting shared, as peers, by the devices that have it on; once two or
more do, an RGB Sync page appears to set it: an effect every device has (solid colour, breathing,
rainbow wave, colour cycle, gradient) or a theme. Each synced device shows it in its nearest
effect, and gets its own lighting back when it leaves. RGB Sync starts off on every device. Every
device keeps its lighting itself.

- **Memory:** Corsair Vengeance RGB and Dominator sticks (DDR4 and DDR5). A stick's lights hang off
  the PC's SMBus, which only a driver reaches, so Keyglow carries a small service of its own,
  Keyglow Lights (`lights/`, C#), installed from the Memory page with Windows' permission. It reaches
  the SMBus through [PawnIO](https://pawnio.eu) (which FanControl installs too), runs as the system
  only while the lighting changes, and stops itself after a minute. Keyglow talks to it through two
  blocks of shared memory, not a port or a pipe. iCUE sets the memory's lights itself, so quit it.
- **Motherboard:** ASRock's Polychrome controller on USB, which runs the board's own lights and its
  RGB and addressable headers (fans, strips), or ASUS's Aura controller on USB (the board's own
  lights and its ARGB headers, one colour and effect each; Aura has no effect speed). The Aura
  support follows OpenRGB's description of the protocol and has not been tried on a real ASUS board;
  with no such board Keyglow just shows none detected. Quit Armoury Crate / Aura Sync, which set the
  lights themselves. An ASUS board shows its default rainbow once the PC is on, whatever was saved to
  it, so Keyglow sets its lighting again at Windows sign-in (a small `--apply-lighting` task; the
  "Set again when Windows starts" switch on the Motherboard page turns it off).
  With **RGB Sync** off, the Motherboard page shows a card for every header, with its effect,
  colour, speed and brightness. Turn on **Match all** to give them all one lighting; turn it off
  and each header has its own again.
  Devices sharing one header share its lighting.
- **GIGABYTE B650M GAMING PLUS WIFI:** Open **Motherboard** to control the single 12 V RGB
  header (LED_C) through its IT5702 USB controller. Choose solid colour, breathing, flash,
  colour cycle or off. RGB Sync uses colour cycle for rainbow and the first colour for
  gradients. A 5 V addressable strip is incompatible with this header. No extra software is
  required. Close other RGB utilities if they override the lighting. Enable **Set again when
  Windows starts** to restore your settings at sign-in. Keyglow leaves controller flash alone.
  This model has been tested with simulated USB reports and awaits physical confirmation.

## Mouse

The wired Endgame Gear OP1 RGB (USB 3367:1905) is detected by its OT vendor collection
(FFA1:00A5, 65-byte Windows feature reports). Live settings are unavailable.
Detection reads only Windows descriptors. It never opens a settings channel or sends
an OP1 8K command to this device.

With the OP1 RGB connected, choose **Mouse → Open capture** for a read-only preview.
Use a local JSON array of ordered exchanges. Each record contains a request hex string
and a reads array of hex strings, each representing 65 bytes including the Windows
report ID. A complete capture includes session, firmware and blocks 0, 1, 2, 3, 4 and 6
for every profile. Maximum size is 128 KiB. Keep captures private. They can include
button mappings and names. Keyglow does not save or apply the preview.
The file decoder uses recorded request order for zero-ID packets. Repeated or stale
replies with identical headers cannot always be detected. The legacy decoder for
independently numbered captures remains separate.

The offline capture preview uses the [OpenMouse OT model table](https://github.com/OpenMouse-Project/mouse-protocol/blob/main/src/endgame-gear/ot.ts)
and [OT protocol notes](https://github.com/Janlhin/Endgame_Gear_Web_Configurator/blob/main/re/FAMILY4_NOTES.md)
as leads. The response headers, packet IDs, profile layout, stage enablement, flags and
units still need confirmation with hardware captures. No values are shown from these
assumptions or from an unsolicited feature report.

The original wired Endgame Gear OP1 8K (USB 3367:1964) supports up to four DPI stages
(50 to 26000 DPI), polling up to 8000 Hz, lift-off distance, Motion Sync, Angle Snapping
and Ripple Control. Keyglow preserves button mappings and indicator colours. Use the vendor
software for separate X and Y sensitivity. Based on the [OP1 8K protocol reference](https://github.com/qsxcv/UnofficialEGGWebConfig/blob/main/notes/Endgame_8k_Mice_MultiDevice_Protocol.md).

The Mouse page sets a LAMZU Maya X (wired, or through its 1K or 8K dongle) or Maya X V2: DPI stages
and their indicator colours, polling rate, lift-off distance, debounce time, sleep time, Motion Sync,
Angle Snapping, Ripple Control and Competition Mode. Changes go to the mouse's active profile at
once, and the mouse keeps them. The protocol follows [Device HUB](https://github.com/pity-zxcv/device-hub)'s
notes and driver (MIT); each model's limits come from LAMZU's own model table. The mouse takes no
part in RGB Sync: it has no lighting of its own beyond the DPI indicator.

The Mouse page also sets the ATK VXE R1 S (the NearLink version, USB 373B:1216 receiver or 373B:124D
cable): its four profiles, up to eight DPI stages (200 to 15000 DPI) and their colours, the mode,
brightness and speed of the light underneath, polling up to 1000 Hz, lift-off distance, debounce time,
sleep time, Motion Sync, Angle Snapping, Ripple Control and Competition Mode, with the battery level
over the receiver. Each of its six buttons can be a mouse, scroll, DPI or profile button, a keyboard
shortcut, rapid fire, a macro of up to 70 steps, or off; one button always stays a left click. The
light underneath shows the colour of the DPI stage in use and takes no part in RGB Sync. Firmware
updates, pairing and factory reset stay in ATK's own software. Other ATK mice use the same receiver: Keyglow asks the mouse which model it is and leaves any other alone. The protocol
follows the notes of [ATK Control](https://github.com/NasirA1991/atk-control) (MIT) and
[hw-re-docs](https://github.com/randalthor17/hw-re-docs). The receiver was tested with the real
mouse; the cable was tested with simulated reports.

## Building

```
powershell -ExecutionPolicy Bypass -File build\bootstrap.ps1
powershell -ExecutionPolicy Bypass -File build\build_app.ps1
```

Tests: `%LOCALAPPDATA%\KeyglowBuild\venv\Scripts\python.exe tests\test_keyglow.py`, and
`tests\test_mouse.py` for the mouse, `tests\test_pc.py` for the PC's lights (its service tests run the built `lights\` service as the
user, with stand-in sticks). The build needs the .NET 10 SDK for `lights\`.
