"""Tests for the BYD config flow."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pybyd import BydAuthenticationError, BydControlPasswordError, BydError
import pytest

from custom_components.byd.const import (
    CONF_BASE_URL,
    CONF_CONTROL_PIN,
    CONF_COUNTRY_CODE,
    CONF_ENABLE_MQTT,
    CONF_PASSWORD,
    CONF_PRESSURE_UNIT,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
    DEFAULT_BASE_URL,
    DEFAULT_COUNTRY_CODE,
    DOMAIN,
)

USER_INPUT = {
    CONF_USERNAME: "driver@example.com",
    CONF_PASSWORD: "hunter2",
    CONF_CONTROL_PIN: "1234",
}


async def test_user_flow_success(hass: HomeAssistant) -> None:
    """A valid login creates a config entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    with patch(
        "custom_components.byd.config_flow._validate_login",
        new=AsyncMock(return_value=None),
    ), patch(
        "custom_components.byd.async_setup_entry",
        return_value=True,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == USER_INPUT[CONF_USERNAME]
    # The country defaults to AU and the API base URL is derived from it.
    assert result["data"] == {
        **USER_INPUT,
        CONF_COUNTRY_CODE: DEFAULT_COUNTRY_CODE,
        CONF_BASE_URL: DEFAULT_BASE_URL,
    }
    assert result["result"].unique_id == "driver@example.com"


@pytest.mark.parametrize(
    ("exception", "expected_error"),
    [
        (BydAuthenticationError("bad creds"), "invalid_auth"),
        (BydError("network"), "cannot_connect"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant, exception: Exception, expected_error: str
) -> None:
    """Login failures surface the correct error and keep the form open."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )

    with patch(
        "custom_components.byd.config_flow._validate_login",
        new=AsyncMock(side_effect=exception),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected_error}


async def test_user_flow_aborts_on_duplicate(hass: HomeAssistant) -> None:
    """A second entry for the same account is rejected."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    MockConfigEntry(
        domain=DOMAIN, unique_id="driver@example.com", data=USER_INPUT
    ).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    with patch(
        "custom_components.byd.config_flow._validate_login",
        new=AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_flow_success(hass: HomeAssistant) -> None:
    """Reauth updates stored credentials on a valid login."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="driver@example.com", data=USER_INPUT
    )
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    with patch(
        "custom_components.byd.config_flow._validate_login",
        new=AsyncMock(return_value=None),
    ), patch("custom_components.byd.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "newpass", CONF_CONTROL_PIN: "9999"}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "newpass"
    assert entry.data[CONF_CONTROL_PIN] == "9999"


async def test_reauth_flow_invalid_auth(hass: HomeAssistant) -> None:
    """A bad reauth login keeps the form open with an error."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="driver@example.com", data=USER_INPUT
    )
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)
    with patch(
        "custom_components.byd.config_flow._validate_login",
        new=AsyncMock(side_effect=BydAuthenticationError("nope")),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "wrong"}
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_reconfigure_updates_only_the_pin(hass: HomeAssistant) -> None:
    """A PIN accepted by BYD is saved and the rest of the entry is untouched."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="driver@example.com",
        data=USER_INPUT,
        options={CONF_SCAN_INTERVAL: "600"},
    )
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    with patch(
        "custom_components.byd.config_flow._validate_control_pin",
        new=AsyncMock(return_value=None),
    ) as validate, patch("custom_components.byd.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CONTROL_PIN: " 654321 "}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert validate.await_args.args[1] == {**USER_INPUT, CONF_CONTROL_PIN: "654321"}
    assert entry.data == {**USER_INPUT, CONF_CONTROL_PIN: "654321"}
    assert entry.options == {CONF_SCAN_INTERVAL: "600"}
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


@pytest.mark.parametrize("pin", ["12345", "1234567", "12a456", ""])
async def test_reconfigure_bad_format_is_not_sent(hass: HomeAssistant, pin: str) -> None:
    """A mistyped PIN never reaches BYD, so it costs no daily attempt."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain=DOMAIN, unique_id="driver@example.com", data=USER_INPUT)
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    with patch(
        "custom_components.byd.config_flow._validate_control_pin", new=AsyncMock()
    ) as validate:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CONTROL_PIN: pin}
        )

    validate.assert_not_awaited()
    assert result["errors"] == {CONF_CONTROL_PIN: "invalid_pin_format"}


@pytest.mark.parametrize(
    ("exception", "expected_errors"),
    [
        (BydControlPasswordError("no", code="5005"), {CONF_CONTROL_PIN: "invalid_pin"}),
        (BydControlPasswordError("no", code="5006"), {CONF_CONTROL_PIN: "pin_locked"}),
        (BydControlPasswordError("no", code="5011"), {CONF_CONTROL_PIN: "pin_not_set"}),
        (BydAuthenticationError("bad creds"), {"base": "invalid_auth"}),
        (BydError("network"), {"base": "cannot_connect"}),
        (RuntimeError("boom"), {"base": "unknown"}),
    ],
)
async def test_reconfigure_errors_keep_the_old_pin(
    hass: HomeAssistant, exception: Exception, expected_errors: dict[str, str]
) -> None:
    """A rejected PIN is reported and the stored one is kept."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain=DOMAIN, unique_id="driver@example.com", data=USER_INPUT)
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    with patch(
        "custom_components.byd.config_flow._validate_control_pin",
        new=AsyncMock(side_effect=exception),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CONTROL_PIN: "654321"}
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == expected_errors
    assert entry.data[CONF_CONTROL_PIN] == USER_INPUT[CONF_CONTROL_PIN]


async def test_validate_control_pin_checks_every_vehicle(hass: HomeAssistant) -> None:
    """The PIN is verified for each vehicle and the client is always closed."""
    from custom_components.byd.config_flow import _validate_control_pin

    with patch("custom_components.byd.config_flow.BydClient") as client_cls:
        client = client_cls.return_value
        client.async_start = AsyncMock()
        client.login = AsyncMock()
        client.async_close = AsyncMock()
        client.get_vehicles = AsyncMock(return_value=[SimpleNamespace(vin="VIN1")])
        client.verify_command_access = AsyncMock(
            side_effect=BydControlPasswordError("no", code="5005")
        )
        with pytest.raises(BydControlPasswordError):
            await _validate_control_pin(hass, {**USER_INPUT, CONF_CONTROL_PIN: "654321"})

    assert client_cls.call_args.args[0].control_pin == "654321"
    client.verify_command_access.assert_awaited_once_with("VIN1")
    client.async_close.assert_awaited_once()


async def test_options_flow(hass: HomeAssistant) -> None:
    """The options flow stores scan interval and MQTT toggle."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain=DOMAIN, data=USER_INPUT)
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_SCAN_INTERVAL: "120", CONF_PRESSURE_UNIT: "psi", CONF_ENABLE_MQTT: False},
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Unchanged options are filled in from their defaults.
    assert result["data"].items() >= {
        CONF_SCAN_INTERVAL: "120",
        CONF_PRESSURE_UNIT: "psi",
        CONF_ENABLE_MQTT: False,
    }.items()
    assert entry.options[CONF_SCAN_INTERVAL] == "120"
