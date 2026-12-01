"""Raw Infinite 200 Pro SDK commands."""

from unitelabs.sdk import Client

from shared.devices import DEVICE_SETS, check_device, current_device_set


async def get_reader():
    device = f"Infinite 200 Pro - {DEVICE_SETS[current_device_set()]}"
    service_id = check_device(device)
    return await Client().get_service(service_id)


async def extend(reader) -> None:
    await reader.carrier_controller.extend()


async def retract(reader) -> None:
    await reader.carrier_controller.retract()


async def read_absorbance(reader, wells: list[str], wavelength_nm: int) -> dict:
    return await reader.measurement_controller.read_absorbance(
        wavelength=wavelength_nm,
        reference_wavelength=0,
        bandwidth=10,
        flashes=10,
        settle_time=0,
        plate_layout="96",
        wells=wells,
    )
