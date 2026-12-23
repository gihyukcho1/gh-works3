# FX5-80SSC-S absolute position at power-on

The available data cannot identify the cause of the intermittent loss of the reference on AX7 or AX8.
One possible cause is a failure to restore the absolute position of one axis at power-on.
A position near zero does not prove that the module registered a new home position.

## Evidence on 2026-12-23

Times are in Korea Standard Time.
The last saved sample on December 22 at 16:56:00 showed AX7 at 91.6002 mm and AX8 at 91.5832 mm.
The first saved sample on December 23 at 10:00:23 showed AX7 at 88.5634 mm and AX8 at -0.1300 mm.
The samples show [Md.101] actual position. The host did not record the power transitions.
The operator confirmed the AX8 reference error and later used No.9001 to register both axes again.
The saved samples do not show a separate AX7 loss at power-on.

The December 2 and December 22 project files contain identical positioning blocks (150 words) and servo parameter blocks (510 words) for both axes.
Both use PA03 = 1, PA14 = 0, Pr.43 = 6, Pr.45 = 0, and Pr.55 = 1.
The saved ST has no automatic home registration on the first scan.
The files do not verify the active parameters in the module.

The [absolute position system](https://dl.mitsubishielectric.com/dl/fa/document/manual/ssc/ib0300253eng/ib0300253engp.pdf#page=280) uses the encoder data and the reference in the motion module.
If restoration fails, the FX5-SSC-S [sets both command values to zero](https://dl.mitsubishielectric.com/dl/fa/document/manual/ssc/ib0300253eng/ib0300253engp.pdf#page=340).
[Pr.55 = 1](https://dl.mitsubishielectric.com/dl/fa/document/manual/ssc/ib0300253eng/ib0300253engp.pdf#page=492) permits positioning when the home request is on.
It does not cause the loss of the reference.
Do not use the absence of error 19A6H as proof that the reference is valid.

## Evidence that can distinguish the causes

Preserve the [Current value history](https://dl.mitsubishielectric.com/dl/fa/document/manual/ssc/ib0300253eng/ib0300253engp.pdf#page=339) for both axes before further power cycles.
The module has four power-off records, four power-on records and one home completion record per axis.
Use the timestamps to select the same power cycle for both axes.
The later registration can replace the earlier home completion record.

1. Compare the command position and servo command before power loss and at restoration.
2. Compare the encoder position within one revolution and the revolution counter at the same times.
3. Check the servo alarm history for AL.25 or AL.E3 at that event.
4. Check the error or warning code at current value restoration for 093CH.

[093CH](https://dl.mitsubishielectric.com/dl/fa/document/manual/ssc/ib0300253eng/ib0300253engp.pdf#page=734) alone cannot identify a defective battery.
If the encoder data remain consistent with physical movement but the restored commands become zero, check the module backup and home completion.
If the servo reports [absolute position loss](https://dl.mitsubishielectric.com/dl/fa/document/manual/ssc/ib0300253eng/ib0300253engp.pdf#page=39), check the encoder and battery circuit for that axis.
A successful restoration followed by a new home completion at a different point indicates a later registration.

## Ubuntu read access

The new `gx-read` command reads one snapshot without GTK.
The source version of GX Monitor now accepts module words in the watch field.
Modbus TCP reads worked on the physical FX5U.
The saved project has no binary SLMP connection or Modbus mapping for the module history.
The snapshot cannot retrieve the stored history.

Only use the following command with a verified binary SLMP TCP connection to module U1.
The example address is a placeholder.
Read the values before a reset or new home registration.

```bash
./gx-read --slmp 192.0.2.10:5002 \
  'U1\G3000:DINT' 'U1\G3002:DINT' 'U1\G3006-U1\G3007' 'U1\G3017' 'U1\G3077' 'U1\G3088' \
  'U1\G3100:DINT' 'U1\G3102:DINT' 'U1\G3106-U1\G3107' 'U1\G3117' 'U1\G3177' 'U1\G3188'
```

The first row reads AX7. The second row reads AX8.
Each row gives [Md.20] command position, [Md.21] machine feed, [Md.23] error, [Md.24] warning, [Md.31] status, [Md.108] servo status and [Md.114] servo alarm.
In the two status words, check [Md.31] bit 3 for a home request and [Md.108] bit 14 for loss of absolute position.
The JSON uses decimal integers. The warning 093CH has decimal value 2364.
[Md.24] shows only the latest warning. A new warning replaces it. An axis error reset clears it.

The SLMP request matched the [manufacturer's binary example](https://dl.mitsubishielectric.com/dl/fa/document/manual/plcf/jy997d56001/jy997d56001k.pdf#page=143).
The GUI rejected a write to a module address.
The CLI and GUI agreed on CPU devices in the simulator.
Verification of module reads on physical hardware still requires a configured SLMP connection.
