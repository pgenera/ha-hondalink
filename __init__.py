from __future__ import annotations

from datetime import timedelta
import logging
import uuid

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import HondaLinkAPI, telematics_platform
from .const import (
    CIG_TELEMATICS_PLATFORMS,
    CONF_ACCESS_TOKEN,
    CONF_CLIENT_REG_KEY,
    CONF_COUNTRY,
    CONF_DEVICE_ID,
    CONF_EMAIL,
    CONF_EXPIRES_AT,
    CONF_HIDAS_IDENT,
    CONF_LANGUAGE,
    CONF_LOCK_COMMAND,
    CONF_PASSWORD,
    CONF_PIN,
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_SESSION_ID,
    CONF_UNLOCK_COMMAND,
    CONF_VEHICLE_INFO,
    CONF_VIN,
    DATA_API,
    DATA_COORDINATOR,
    DEFAULT_LOCK_COMMAND,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_UNLOCK_COMMAND,
    DOMAIN,
    EV_DASHBOARD_PLATFORMS,
)
from .coordinator import HondaLinkDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.LOCK,
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
    Platform.SWITCH,
    Platform.TIME,
    Platform.SELECT,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})

    data = dict(entry.data)
    changed = False
    if not data.get(CONF_DEVICE_ID):
        data[CONF_DEVICE_ID] = str(uuid.uuid4())
        changed = True
    if not data.get(CONF_SESSION_ID):
        data[CONF_SESSION_ID] = str(uuid.uuid4())
        changed = True
    if changed:
        hass.config_entries.async_update_entry(entry, data=data)

    session = async_create_clientsession(hass, cookie_jar=aiohttp.CookieJar())
    api = HondaLinkAPI(
        session,
        email=data[CONF_EMAIL],
        password=data[CONF_PASSWORD],
        pin=entry.options.get(CONF_PIN, data.get(CONF_PIN)),
        vin=data[CONF_VIN],
        client_reg_key=data.get(CONF_CLIENT_REG_KEY),
        access_token=data.get(CONF_ACCESS_TOKEN),
        refresh_token=data.get(CONF_REFRESH_TOKEN),
        expires_at=data.get(CONF_EXPIRES_AT),
        country=data.get(CONF_COUNTRY, "US"),
        language=data.get(CONF_LANGUAGE, "en"),
        hidas_ident=data.get(CONF_HIDAS_IDENT),
        device_id=data[CONF_DEVICE_ID],
        session_id=data[CONF_SESSION_ID],
        lock_command=entry.options.get(CONF_LOCK_COMMAND, DEFAULT_LOCK_COMMAND),
        unlock_command=entry.options.get(CONF_UNLOCK_COMMAND, DEFAULT_UNLOCK_COMMAND),
        telematics_platform=telematics_platform(data.get(CONF_VEHICLE_INFO)),
    )
    await api.async_ensure_login()

    auth_data = api.export_auth_data()
    if any(data.get(key) != value for key, value in auth_data.items()):
        hass.config_entries.async_update_entry(entry, data={**data, **auth_data})

    platform = api.telematics_platform
    _LOGGER.debug("HondaLink vehicle TelematicsPlatform: %s", platform or "(not reported)")
    known = CIG_TELEMATICS_PLATFORMS + EV_DASHBOARD_PLATFORMS
    if platform and platform not in known:
        _LOGGER.warning(
            "HondaLink vehicle reports TelematicsPlatform %s; this integration is only "
            "confirmed on %s. Setup will try both dashboard request types (see issue #4)",
            platform,
            "/".join(known),
        )

    coordinator = HondaLinkDataUpdateCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    hass.data[DOMAIN][entry.entry_id] = {
        DATA_API: api,
        DATA_COORDINATOR: coordinator,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_entry_updated))
    return True


async def _async_entry_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Apply option changes in-place without reloading when auth tokens update."""
    entry_data = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if not entry_data:
        return
    api: HondaLinkAPI = entry_data[DATA_API]
    coordinator: HondaLinkDataUpdateCoordinator = entry_data[DATA_COORDINATOR]

    api.pin = entry.options.get(CONF_PIN, entry.data.get(CONF_PIN))
    api.lock_command = entry.options.get(CONF_LOCK_COMMAND, DEFAULT_LOCK_COMMAND)
    api.unlock_command = entry.options.get(CONF_UNLOCK_COMMAND, DEFAULT_UNLOCK_COMMAND)

    interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    new_interval = timedelta(minutes=interval)
    if coordinator.update_interval != new_interval:
        coordinator.update_interval = new_interval


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unload_ok
