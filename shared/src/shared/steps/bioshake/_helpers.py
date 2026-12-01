"""Raw BioShake SDK commands."""

from unitelabs.sdk import Client

from shared.devices import DEVICE_SETS, check_device, current_device_set


async def get_shaker():
    device = f"BioShake 3000-T elm - {DEVICE_SETS[current_device_set()]}"
    service_id = check_device(device)
    return await Client().get_service(service_id)


async def secure_clamp(shaker) -> None:
    await shaker.clamp_controller.secure()


async def shake(shaker, rpm: int, duration_s: int) -> None:
    await shaker.shaker_controller.start_for_time(speed=rpm, acceleration=5, duration=duration_s)


async def release_clamp(shaker) -> None:
    await shaker.clamp_controller.release()
