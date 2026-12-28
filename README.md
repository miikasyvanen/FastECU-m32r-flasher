# FastECU-m32r-flasher
Tool to flash bricked Subaru Hitachi ECUs

### Supported ECUs
- WA12212920WWW / UJ20
  - Subaru Impreza MY99-00 Turbo
  - Subaru Legacy B4 Twin Turbo rev. A/B/C
  - Subaru Forester Turbo MY99-00

- WA12212930WWW / UJ30
  - Subaru Legacy 2.0 MY99 N/A

- WA12212970WWW / UJ70 (JTAG, Windows only)
  - Subaru Legacy BP5 2.0 MY07 N/A JDM (22611-AM130, ROM 4B44307106)

### Future supported ECUs
- WA12212940WWW / UJ40 (K-Line)
- WA12212970WWW / UJ70 (K-Line)
- WA12212970WWW / UJ70 (CAN)

--------

## Using FastECU-m32r-flasher

### WA12212920WWW / UJ20
- Connect +12v and GND to ECU power pins (IGN SW + CONTROL POWER and GND) ready to apply power
- Connect FTDI / CH340-based OBD adapter via K-Line to ECU K-Line pin, +12v and GND pins to same power as ECU
- Connect wire to VPP (TP13 on bottom of PCB or ECU connector 'Line End Check 1' pin) to be ready to connect +12v
- Connect wire to MOD1 (TP92 on bottom of PCB or HL06 on top) to be ready to connect +12v

Run software and apply power to ECU. Connect VPP wire to +12v and after that MOD1 wire to +12v. Select file to upload with "Select File"-button and click "Write Flash"-button to start kernel upload. When messagebox appears, remove MOD1 wire from +12v and press ok. Take a zip from coffee and watch your ECU to come alive again :)

[UJ20 MOD1 and VPP testpoints](https://github.com/miikasyvanen/FastECU-m32r-flasher/blob/main/images/uj20_bottom_mod1_vpp.jpg)

[UJ20 ECU connector](https://github.com/miikasyvanen/FastECU-m32r-flasher/blob/main/images/uj20_ecu_connector.jpg)

### WA12212930WWW / UJ30
- Connect +12v and GND to ECU power pins (IGN SW + CONTROL POWER and GND) ready to apply power
- Connect FTDI / CH340-based OBD adapter via K-Line to ECU K-Line pin, +12v and GND pins to same power as ECU
- Connect wire to VPP (TP16 on bottom of PCB or via on top of PCB shown in picture or ECU connector 'Line End Check 1' pin) to be ready to connect +12v
- Connect wire to MOD1 (HL14 on top/bottom of PCB) to be ready to connect +12v

Run software and apply power to ECU. Connect VPP wire to +12v and after that MOD1 wire to +12v. Select file to upload with "Select File"-button and click "Write Flash"-button to start kernel upload. When messagebox appears, remove MOD1 wire from +12v and press ok. Take a zip from coffee and watch your ECU to come alive again :)

[UJ30 MOD1 and VPP testpoints](https://github.com/miikasyvanen/FastECU-m32r-flasher/blob/main/images/uj30_top_mod1_vpp.jpg)

### WA12212970WWW / UJ70
**A bricked UJ70 can not be reached via K-Line or CAN, so it is written over JTAG.** With the bad ROM that killed two of these ECUs the CPU hangs about 9 ms after every reset, before the program has handled a single K-Line byte. CAN is started and sends a few frames, but the ECU never answers a request. The watchdog resets the CPU and it all starts again. VPP and MOD1 voltage is not needed for JTAG.

**Do not use the +12v MOD1 method of UJ20 / UJ30 on this ECU!** MOD0, MOD1 and FP of the M32170 are 5V pins (absolute maximum VCCE + 0.3V), +12v can destroy the CPU.

The CPU manual also describes a boot mode over serial port SIO1. Nobody has tried it on this ECU as far as we know. JTAG is simpler: five solder bridges and six wires. For the record: [UJ70 boot mode pins](https://github.com/miikasyvanen/FastECU-m32r-flasher/blob/main/images/uj70_boot_mode_pins.jpg)

You need a CH347 adapter with 5V level (tested with Waveshare USB to UART/I2C/SPI/JTAG, both DIP switches ON), its driver and 64-bit Python 3.

- With ECU power off, solder bridges A to E and wires from header N002 to adapter as shown in picture. Keep wires short (10-15 cm)

| N002 pin | 1 | 2 | 6 | 7 | 8 | 10 |
|---|---|---|---|---|---|---|
| Signal | TDO | TCK | TDI | TRST | TMS | GND |

- Do not bridge the empty pads between resistors 202 and 103 (above C), that disables JTAG
- Leave N002 pins 3, 4, 5, 9 and adapter VCC open
- Connect four power wires as shown in ECU connector picture: +12v to T3 pins 3 and 6, GND to T2 pins 3 and 22. Note: the similar looking SH7058 ECU has GND on T3 pin 6!

Run software, select "WA12212970WWW (M32170, JTAG)", select file to upload with "Select File"-button, apply power to ECU and click "Write Flash"-button. Whole flash is first read to a backup file, then software shows which blocks differ and asks before writing them. The first 16 KB (reset code and factory CAN loader) are never written. When done, switch +12v off, unplug the JTAG adapter, switch +12v on and use "ECU Init"-button to see that ECU is alive again.

Serial Port setting is not used for JTAG, the scripts find the CH347 adapter by themselves. It is needed only for "ECU Init", which talks via a separate K-Line adapter (ECU connector T2 pin 30). This is optional, you can also check the ECU with a scan tool via CAN.

[UJ70 N002 JTAG header](https://github.com/miikasyvanen/FastECU-m32r-flasher/blob/main/images/uj70_n002_jtag.jpg)

[UJ70 ECU connector](https://github.com/miikasyvanen/FastECU-m32r-flasher/blob/main/images/uj70_ecu_connector.png)

[UJ70 software screenshots](https://github.com/miikasyvanen/FastECU-m32r-flasher/blob/main/images/uj70_software.png)

Scripts in `scripts/uj70` can also be used without this software. They come from [subaru-hitachi-m32r-ecu](https://github.com/szojox/subaru-hitachi-m32r-ecu), where you find more photos, how the M32170 debug port works, an emulator to check a ROM before flashing it, and definitions.
