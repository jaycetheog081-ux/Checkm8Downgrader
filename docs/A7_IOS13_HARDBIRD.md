# A7 iOS 13 + hardbird SEP research notes

**Status: research notes only. There is no working A7 iOS 13 downgrade/port in this build.**

## What hardbird actually is

[`cxdxn1/hardbird_attack`](https://github.com/cxdxn1/hardbird_attack) is a
PongoOS module for Apple A7 (CPID `0x8960`). It abuses the A7 AMCC / TZ
remapping to make the SEP/TZ DRAM range readable and writable **from within
PongoOS**:

1. Boot PongoOS on the A7 device via checkm8 (the upstream proof of concept
   uses checkra1n-1337: `checkra1n-1337 -cpk build/Pongo.bin`).
2. In `pongoterm`, send and load the module:
   ```
   /send build/hardbird_attack
   modload hardbird_attack
   hardbird_attack
   ```
3. The module programs the AMCC memsize/TZ registers, locks TZ, boots TZ0 and
   maps `0x800000000..0x801300000`, giving TZ/SEP read/write.

The source and its MIT license are vendored under `research/hardbird_attack/` for
reference. It is not executed by Checkm8 Downgrader.

## Why this is not yet an iOS 13 port

- **It runs in PongoOS, not iOS.** TZ read/write is a primitive, not an iOS 13
  installer, boot chain, SEP bypass or activation bypass.
- **It is A7-only and experimental.** The PongoOS fork in the proof of concept
  carries a separate mailbox-register fix for non-A10 devices. A Windows-native
  PongoOS loader is not currently bundled, and the upstream flow uses
  checkra1n-1337 + pongoterm.
- **iOS 13 on A7 still needs a full strategy** for SEP, baseband, APTicket /
  boot-nonce, iBSS/iBEC/kernelcache/DeviceTree/trustcache and the root filesystem.
  hardbird supplies none of those pieces by itself.
- **No public end-to-end A7 iOS 13 + hardbird port has been validated here.**
  Shipping a button that claims to do this would risk bootlooping or bricking
  test devices.

## What would be needed for a real implementation

1. A Windows-native checkm8 -> PongoOS loader (checkm8, signatures patches,
   PongoOS upload and pongoterm-compatible USB console).
2. Build/ship the `tz0` PongoOS fork and `hardbird_attack` module, then verify TZ
   r/w on a physical A7 device.
3. Research and implement the SEP/TZ patch set needed to let an iOS 13 boot chain
   run (or a seprmvr64-style kernel patch path), plus a tethered boot flow that
   re-uploads iBSS/iBEC/kernel on every boot.
4. Validate on a disposable A7 device with SHSH2 blobs for the target iOS 13
   build. This is destructive research work and cannot be tested in CI.

If you want to experiment, the upstream proof of concept is the place to start.
Do not use a daily-driver phone.
