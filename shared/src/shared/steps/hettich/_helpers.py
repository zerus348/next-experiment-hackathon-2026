"""Hettich SDK operations."""

from unitelabs.sdk import Client

from shared.devices import DEVICE_SETS, check_device, current_device_set


async def get_service():
    suffix = DEVICE_SETS[current_device_set()]
    service_id = check_device(f"SBS 300 Robotic - {suffix}")
    return await Client().get_service(service_id)


async def select_position(position):
    await (await get_service()).rotor_movement_controller.move_to(position=position, fast=True)


async def open_door():
    await (await get_service()).door_controller.open()


async def close_door():
    await (await get_service()).door_controller.close()


async def configure_spin(settings):
    service = await get_service()
    config = await service.centrifuge_controller.get_config()
    await service.centrifuge_controller.update(radius=config["Radius"], **settings)


async def start_spin():
    await (await get_service()).centrifuge_controller.start()


async def acknowledge_cycles():
    await (await get_service()).error_controller.acknowledge_max_cycles()
