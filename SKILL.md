---
name: flipper-zero-studio
description: Flipper Zero über den MCP-Server flipper-zero-studio steuern und FAP-Apps entwickeln. Nutzt echte Hardware per USB/Bluetooth-Serial oder die VM-Sandbox.
---

# Flipper Zero Studio

## Start

- MCP (stdio): `flipper-studio mcp`
- Konfiguration: `flipper-studio config`
- Status: `flipper-studio status`

## Regeln

1. Zuerst `flipper_status` aufrufen und `mode_label` prüfen: `USB`, `BT` oder `VM-SANDBOX`.
2. `VM-SANDBOX` bedeutet Simulation. Ergebnisse dort nicht als echte Hardware-Aktion ausgeben.
3. IR-Fernbedienung: `flipper_ir_install_preset` mit `preset=blaupunkt_tv`, danach `flipper_ir_send` mit `file=/ext/infrared/Blaupunkt_TV.ir` und `signal=Power` (oder `Vol_up`, `Vol_dn`, `Mute`, `Source`).
4. Apps: `flipper_app_scaffold` → `flipper_app_build` → `flipper_app_run_sandbox` oder `flipper_app_deploy_and_run`.
5. Sub-GHz senden nur mit `confirm_legal=true`, nur auf erlaubten Frequenzen und nur für eigene Geräte.
6. BadUSB-Skripte nur ablegen, nicht ungefragt ausführen. Nur für eigene Geräte.
7. Firmware nur prüfen (`flipper_firmware_check`). Installation nur nach ausdrücklicher Bestätigung.
8. ESP32: `flipper_esp32_flash_plan` liefert Befehle, flasht aber nichts.

## Bluetooth

Der Flipper Zero nutzt BLE. Eine serielle BLE-Brücke bereitstellen und `FLIPPER_BT_PORT` setzen, dann `flipper_connect` mit `mode=bluetooth`.
