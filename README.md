# Safera BLE

Home Assistant integration for Safera stove guards and Røroshetta cooker hoods.
It communicates locally over Bluetooth Low Energy (BLE); no Safera cloud
account or cloud connection is required.

<p align="center">
  <img src="custom_components/safera_ble/brand/logo.png" alt="Røroshetta wordmark">
</p>

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=wouterjdb&repository=safera-ble-home-assistant&category=integration)

> This is an independent, community-maintained project. It is not affiliated
> with, endorsed by, or supported by Safera or Røroshetta. The text-only
> Røroshetta wordmark artwork is community-created and is not an official logo.
> The BLE protocol is reverse-engineered and may vary between device models or
> firmware versions.

## Requirements

- A recent Home Assistant installation with its Bluetooth integration enabled.
- A Safera BLE stove guard or Røroshetta hood within Bluetooth range.
- Either a local Bluetooth adapter supported by Home Assistant or an ESPHome
  Bluetooth proxy connected to Home Assistant. For a proxy, enable active
  connections (`bluetooth_proxy: active: true`) and place it close enough to
  the Safera device.
- Only one central device can normally connect to the Safera unit at a time.
  Close the Safera phone app while Home Assistant is connected.

The integration does not require the ESPHome add-on if a working Bluetooth
adapter or proxy is already available.

## Install

### HACS

Until this repository is included in HACS's default store, add it as a custom
repository:

1. In Home Assistant, open **HACS → Integrations**.
2. Open the menu in the upper-right corner and select **Custom repositories**.
3. Add `https://github.com/wouterjdb/safera-ble-home-assistant` and choose
   **Integration**.
4. Find **Safera BLE**, select **Download**, and restart Home Assistant.

The button above opens the repository in HACS when HACS is installed.

### Manual

1. Copy `custom_components/safera_ble` from this repository into the
   Home Assistant configuration directory's `custom_components` folder:
   `<config>/custom_components/safera_ble`.
2. Restart Home Assistant.

## Add the device

1. Make sure the Bluetooth adapter or ESPHome proxy is online in Home Assistant.
2. Close the Safera phone app so it does not hold the BLE connection.
3. Open **Settings → Devices & services → Add integration**, search for
   **Safera BLE**, and choose the discovered device.
4. If Home Assistant reports a BLE authentication or pairing error, open the
   integration's options and enable **Allow BLE pairing**. If the device still
   refuses the connection, use its pairing/OK control as described by its
   manual, then retry.

The integration can also be added from a Bluetooth discovery notification.
It identifies devices by the Safera BLE service UUID and prevents adding the
same Bluetooth address twice.

## Entities and behavior

For devices that report hood data, the integration provides:

- **Hood fan**: on/off, discrete speed steps, and the **Automatic** preset.
  The separate **Fan auto control enabled** switch is retained for existing
  automations and direct control. Recent Home Assistant versions show buttons
  for the reported fan steps when the number of steps is small enough;
  otherwise they show a slider.
- **Hood light**: on/off, brightness, and color temperature when supported by
  the device.
- **Light auto control enabled**: enables or disables the hood's own automatic
  light control.
- **Mark filter as changed**: reset the hood's filter-maintenance indicator
  after cleaning or replacement.

The automatic controls indicate whether the hood's sensor-driven mode is
enabled; they are not indicators that the fan or light is currently on. The
fan and light entities report their own on/off state separately. The hood may
also change automatic-mode state itself according to its configured cooking
behavior.

The integration exposes the sensor report's environmental and safety data,
including ambient/surface temperature, humidity, air-quality readings,
cooktop power, device state, and sensor/PCU diagnostics. If the device reports
a DCV ventilation node, its ventilation and motor values are exposed as
additional sensors.

On the tested four-step Røroshetta unit, fan steps map to device values
`30, 60, 90, 120`, shown in Home Assistant as `25%, 50%, 75%, 100%`. Other
models have not been verified against that mapping. A fan turn-off command
stops the current fan step; use the automatic control switch to disable auto
mode itself.

## Troubleshooting

### The device is not discovered

- Confirm the proxy is online in Home Assistant and configured for active BLE
  connections.
- Move the proxy closer to the hood or stove guard.
- Close the Safera phone app and wait for Home Assistant to scan again.
- Confirm Bluetooth is enabled in Home Assistant and the Safera unit is
  powered.

### Authentication or GATT errors

For connection, pairing, or Bluetooth read failures, check **Settings →
System → Repairs** for a guided recovery after one hour without a successful
report. Brief dropouts do not create a repair. The outage timer survives
integration reloads and setup retries, but resets when Home Assistant restarts.
A successful report clears the issue.

The repair shows whether a connectable Bluetooth adapter or proxy is available,
whether the device has been seen, and the outcome of the last connection and
setup attempt. A check mark for a connectable path means Home Assistant has
seen the device through a connectable scanner, or already has a connection;
it does not guarantee that the next connection will succeed. Submit to request
an active scan and retry, or to refresh the existing connection. Pairing is
only required when the device reports an authentication error or pairing
itself fails.

After a failed read the integration discards the connection and reconnects on
the next update. If failures continue, check the device's power, proxy
connectivity and Bluetooth range; software retries cannot restore a device
that is not visible to a connectable adapter or proxy.

Enable **Allow BLE pairing** in the integration options when prompted. Pairing
is local and does not send hood-control commands. Some firmware requires the
device's pairing/OK control to be pressed before it accepts a new central.

### The phone app cannot connect

The hood normally permits one BLE central at a time. Disable the Safera BLE
integration temporarily in Home Assistant before using the phone app, then
re-enable it afterward.

### Collecting diagnostic logs

To temporarily enable integration debug logs, add this to Home Assistant's
`configuration.yaml`, restart Home Assistant, and reproduce the issue:

```yaml
logger:
  logs:
    custom_components.safera_ble: debug
```

Remove the setting after troubleshooting to avoid unnecessary log volume.
Include the full Safera BLE setup or update error and the debug messages leading
up to the disconnect; the disconnect warning alone does not identify the cause.
Also note whether the connection uses a local adapter or an ESPHome proxy and
its firmware version. Remove Bluetooth addresses and other personal details
before sharing logs.

## Protocol background and development

This integration uses a reverse-engineered BLE protocol. Background research
is available in the separate
[Safera BLE protocol repository](https://github.com/magicus/safera-ble); its
files are not included here.

Run the unit tests from the repository root with:

```shell
py -m unittest discover -s tests -v
```

## License

The integration source and documentation are distributed under the MIT License;
see [`LICENSE`](./LICENSE). Brand assets are excluded from that license and
remain the property of their respective rights holders.

## HACS publication status

This repository is prepared for installation as a HACS custom repository.
Being listed in HACS's default store is a separate step: the repository needs
passing HACS and Hassfest checks, a useful GitHub description and topics,
issues enabled, at least one published GitHub release (not just a tag), and a
pull request to
[`hacs/default`](https://github.com/hacs/default). Until that is completed,
use the custom-repository installation steps above.
