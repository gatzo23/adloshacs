"""Config and Options Flow for Adlos integration."""

from __future__ import annotations

import os
import io
import time
import json
import base64
import secrets
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.components import persistent_notification
from homeassistant.helpers import selector

from .const import (
    DOMAIN,
    DEFAULT_SERVER_URL,
    DEFAULT_BOT_NAME,
    DEFAULT_NEWS_CATEGORIES,
    DEFAULT_QUIET_START,
    DEFAULT_QUIET_END,
    NEWS_CATEGORIES,
    CONF_SERVER_URL,
    CONF_BOT_NAME,
    CONF_BOT_ID,
    CONF_PAIRED_USERS,
    CONF_ROOM_ID,
    CONF_TARGET_CONTACTS,
    CONF_NEWS_CATEGORIES,
    CONF_NEWS_CUSTOM_FEEDS,
    CONF_ASSISTANT_PERSON,
    CONF_ASSISTANT_DESK_SENSOR,
    CONF_ASSISTANT_WEATHER,
    CONF_ASSISTANT_CALENDAR,
    CONF_ASSISTANT_TODO,
    CONF_ASSISTANT_STATUS_CAMERA,
    CONF_ASSISTANT_CONVERSATION_AGENT,
    CONF_ASSISTANT_QUIET_START,
    CONF_ASSISTANT_QUIET_END,
    CONF_URL,
)
from .pocketbase_listener import get_clean_base_url


def generate_bot_id() -> str:
    """Generates a persistent 15-character bot ID (ha_ + 12 hex characters)."""
    return f"ha_{secrets.token_hex(6)}"


def generate_qr_code(hass, text: str) -> tuple[str, str]:
    """Generates QR code PNG and returns local HA URL and base64 data URI."""
    try:
        import qrcode
        img = qrcode.make(text)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
        data_uri = f"data:image/png;base64,{b64}"

        www_dir = hass.config.path("www")
        os.makedirs(www_dir, exist_ok=True)
        img_path = os.path.join(www_dir, "adlos_qr.png")
        img.save(img_path)
        local_url = f"/local/adlos_qr.png?t={int(time.time())}"
        return local_url, data_uri
    except Exception:
        return "", ""


class ChadAppConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Adlos."""
    VERSION = 1

    def __init__(self):
        """Initialize config flow."""
        self._user_input: dict = {}
        self._bot_id: str = ""

    async def async_step_user(self, user_input=None):
        """Step 1: Configuration of server and bot name."""
        errors = {}

        if user_input is not None:
            server_url = get_clean_base_url(user_input.get(CONF_SERVER_URL, DEFAULT_SERVER_URL))
            bot_name = (user_input.get(CONF_BOT_NAME) or DEFAULT_BOT_NAME).strip()
            bot_id = generate_bot_id()

            self._user_input = {
                CONF_SERVER_URL: server_url,
                CONF_URL: server_url,
                CONF_BOT_NAME: bot_name,
                CONF_BOT_ID: bot_id,
                CONF_ROOM_ID: bot_id,
                CONF_PAIRED_USERS: {},
                CONF_TARGET_CONTACTS: "",
            }
            self._bot_id = bot_id
            return await self.async_step_pair()

        data_schema = vol.Schema({
            vol.Required(CONF_SERVER_URL, default=DEFAULT_SERVER_URL): str,
            vol.Required(CONF_BOT_NAME, default=DEFAULT_BOT_NAME): str,
        })

        return self.async_show_form(
            step_id="user", data_schema=data_schema, errors=errors
        )

    async def async_step_pair(self, user_input=None):
        """Step 2: Display QR Code for instant pairing with Adlos App."""
        if user_input is not None:
            return self.async_create_entry(
                title=f"Adlos ({self._user_input.get(CONF_BOT_NAME, DEFAULT_BOT_NAME)})",
                data=self._user_input,
            )

        bot_id = self._user_input.get(CONF_BOT_ID, self._bot_id)
        bot_name = self._user_input.get(CONF_BOT_NAME, DEFAULT_BOT_NAME)
        server_url = self._user_input.get(CONF_SERVER_URL, DEFAULT_SERVER_URL)

        # Standard Adlos bot / service QR code format
        qr_payload = json.dumps({
            "action": "adlos_bot",
            "id": bot_id,
            "name": bot_name,
            "url": server_url,
            "home_server": server_url,
        })

        local_url, data_uri = await self.hass.async_add_executor_job(
            generate_qr_code, self.hass, qr_payload
        )

        # Create persistent notification in HA
        try:
            notification_msg = (
                f"### 📱 Adlos App Kopplung\n\n"
                f"Scanne diesen QR-Code in deiner Adlos-App unter **'Kontakt hinzufügen'**:\n\n"
                f"![QR-Code]({local_url})\n\n"
                f"- **Bot-ID:** `{bot_id}`\n"
                f"- **Name:** `{bot_name}`\n"
                f"- **Server:** `{server_url}`\n\n"
                f"```json\n{qr_payload}\n```"
            )
            persistent_notification.async_create(
                self.hass,
                notification_msg,
                title="Adlos QR-Code",
                notification_id="adlos_pairing_qr",
            )
        except Exception:
            pass

        return self.async_show_form(
            step_id="pair",
            data_schema=vol.Schema({}),
            description_placeholders={
                "bot_id": bot_id,
                "bot_name": bot_name,
                "server_url": server_url,
                "qr_image": f"![QR-Code]({local_url})" if local_url else "",
                "qr_payload": qr_payload,
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return ChadAppOptionsFlowHandler(config_entry)


class ChadAppOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle Adlos options."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize options flow."""
        self._config_entry = config_entry

    @property
    def config_entry(self) -> config_entries.ConfigEntry:
        """Return the config entry."""
        try:
            entry = super().config_entry
            if entry is not None:
                return entry
        except Exception:
            pass
        return self._config_entry

    async def async_step_init(self, user_input=None):
        """Manage Adlos options and show QR Code."""
        if user_input is not None:
            server_url = get_clean_base_url(user_input.get(CONF_SERVER_URL, DEFAULT_SERVER_URL))
            bot_name = (user_input.get(CONF_BOT_NAME) or DEFAULT_BOT_NAME).strip()

            new_options = dict(self.config_entry.options)
            new_options[CONF_SERVER_URL] = server_url
            new_options[CONF_URL] = server_url
            new_options[CONF_BOT_NAME] = bot_name
            new_options[CONF_NEWS_CATEGORIES] = user_input.get(
                CONF_NEWS_CATEGORIES, DEFAULT_NEWS_CATEGORIES
            )
            new_options[CONF_NEWS_CUSTOM_FEEDS] = (
                user_input.get(CONF_NEWS_CUSTOM_FEEDS) or ""
            ).strip()
            for opt_key in (
                CONF_ASSISTANT_PERSON,
                CONF_ASSISTANT_DESK_SENSOR,
                CONF_ASSISTANT_WEATHER,
                CONF_ASSISTANT_TODO,
                CONF_ASSISTANT_STATUS_CAMERA,
                CONF_ASSISTANT_CONVERSATION_AGENT,
            ):
                new_options[opt_key] = (user_input.get(opt_key) or "").strip()
            raw_cals = user_input.get(CONF_ASSISTANT_CALENDAR)
            if isinstance(raw_cals, list):
                new_options[CONF_ASSISTANT_CALENDAR] = [str(c).strip() for c in raw_cals if str(c).strip()]
            elif isinstance(raw_cals, str) and raw_cals.strip():
                new_options[CONF_ASSISTANT_CALENDAR] = [raw_cals.strip()]
            else:
                new_options[CONF_ASSISTANT_CALENDAR] = []
            new_options[CONF_ASSISTANT_QUIET_START] = (
                user_input.get(CONF_ASSISTANT_QUIET_START) or DEFAULT_QUIET_START
            ).strip()
            new_options[CONF_ASSISTANT_QUIET_END] = (
                user_input.get(CONF_ASSISTANT_QUIET_END) or DEFAULT_QUIET_END
            ).strip()

            new_data = dict(self.config_entry.data)
            data_changed = False
            for key in (CONF_SERVER_URL, CONF_URL):
                if new_data.get(key) != server_url:
                    new_data[key] = server_url
                    data_changed = True

            # Keep existing bot_id
            bot_id = self.config_entry.data.get(CONF_BOT_ID) or self.config_entry.options.get(CONF_BOT_ID)
            if bot_id:
                new_options[CONF_BOT_ID] = bot_id

            if user_input.get("clear_paired_users"):
                new_options[CONF_PAIRED_USERS] = {}
                new_options[CONF_TARGET_CONTACTS] = ""

                # Also clear entry.data if present
                if CONF_PAIRED_USERS in new_data or CONF_TARGET_CONTACTS in new_data:
                    new_data[CONF_PAIRED_USERS] = {}
                    new_data[CONF_TARGET_CONTACTS] = ""
                    data_changed = True

                # Remove any existing individual user notify entities from Entity Registry
                try:
                    from homeassistant.helpers import entity_registry as er
                    ent_reg = er.async_get(self.hass)
                    entries = er.async_entries_for_config_entry(ent_reg, self.config_entry.entry_id)
                    for ent in entries:
                        if ent.unique_id.startswith(f"{DOMAIN}_notify_user_"):
                            ent_reg.async_remove(ent.entity_id)
                except Exception:
                    pass

            if data_changed:
                self.hass.config_entries.async_update_entry(self.config_entry, data=new_data)

            new_options.pop("clear_paired_users", None)
            return self.async_create_entry(title="", data=new_options)

        bot_id = (
            self.config_entry.options.get(CONF_BOT_ID)
            or self.config_entry.data.get(CONF_BOT_ID)
            or "homeassistant_bot"
        )
        bot_name = (
            self.config_entry.options.get(CONF_BOT_NAME)
            or self.config_entry.data.get(CONF_BOT_NAME)
            or DEFAULT_BOT_NAME
        )
        server_url = get_clean_base_url(
            self.config_entry.options.get(CONF_SERVER_URL)
            or self.config_entry.data.get(CONF_SERVER_URL)
            or self.config_entry.options.get(CONF_URL)
            or self.config_entry.data.get(CONF_URL)
            or DEFAULT_SERVER_URL
        )

        qr_payload = json.dumps({
            "action": "adlos_bot",
            "id": bot_id,
            "name": bot_name,
            "url": server_url,
            "home_server": server_url,
        })
        local_url, _ = await self.hass.async_add_executor_job(
            generate_qr_code, self.hass, qr_payload
        )

        paired_users = self.config_entry.options.get(
            CONF_PAIRED_USERS,
            self.config_entry.data.get(CONF_PAIRED_USERS, {})
        )
        users_count = len(paired_users) if isinstance(paired_users, dict) else 0

        default_news_categories = self.config_entry.options.get(
            CONF_NEWS_CATEGORIES, DEFAULT_NEWS_CATEGORIES
        )
        default_news_custom_feeds = self.config_entry.options.get(
            CONF_NEWS_CUSTOM_FEEDS, ""
        )
        default_person = self.config_entry.options.get(CONF_ASSISTANT_PERSON, "")
        default_desk = self.config_entry.options.get(CONF_ASSISTANT_DESK_SENSOR, "")
        default_weather = self.config_entry.options.get(CONF_ASSISTANT_WEATHER, "")
        raw_default_cal = self.config_entry.options.get(CONF_ASSISTANT_CALENDAR, [])
        if isinstance(raw_default_cal, str):
            default_calendar = [raw_default_cal.strip()] if raw_default_cal.strip() else []
        elif isinstance(raw_default_cal, list):
            default_calendar = [str(c).strip() for c in raw_default_cal if str(c).strip()]
        else:
            default_calendar = []
        default_todo = self.config_entry.options.get(CONF_ASSISTANT_TODO, "")
        default_cam = self.config_entry.options.get(CONF_ASSISTANT_STATUS_CAMERA, "")
        default_agent = self.config_entry.options.get(CONF_ASSISTANT_CONVERSATION_AGENT, "")
        default_quiet_start = self.config_entry.options.get(CONF_ASSISTANT_QUIET_START, DEFAULT_QUIET_START)
        default_quiet_end = self.config_entry.options.get(CONF_ASSISTANT_QUIET_END, DEFAULT_QUIET_END)

        category_options = [
            selector.SelectOptionDict(value=key, label=meta["label"])
            for key, meta in NEWS_CATEGORIES.items()
        ]

        def _opt_entity(key: str, current_val: str):
            if current_val:
                return vol.Optional(key, description={"suggested_value": current_val})
            return vol.Optional(key)

        options_schema = vol.Schema({
            vol.Required(CONF_SERVER_URL, default=server_url): str,
            vol.Required(CONF_BOT_NAME, default=bot_name): str,
            vol.Optional(
                CONF_NEWS_CATEGORIES,
                default=default_news_categories,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=category_options,
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_NEWS_CUSTOM_FEEDS,
                default=default_news_custom_feeds,
            ): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
            _opt_entity(CONF_ASSISTANT_PERSON, default_person): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="person")
            ),
            _opt_entity(CONF_ASSISTANT_DESK_SENSOR, default_desk): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor")
            ),
            _opt_entity(CONF_ASSISTANT_WEATHER, default_weather): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="weather")
            ),
            vol.Optional(
                CONF_ASSISTANT_CALENDAR,
                default=default_calendar,
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="calendar", multiple=True)
            ),
            _opt_entity(CONF_ASSISTANT_TODO, default_todo): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="todo")
            ),
            _opt_entity(CONF_ASSISTANT_STATUS_CAMERA, default_cam): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="camera")
            ),
            _opt_entity(CONF_ASSISTANT_CONVERSATION_AGENT, default_agent): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="conversation")
            ),
            vol.Optional(
                CONF_ASSISTANT_QUIET_START,
                default=default_quiet_start,
            ): str,
            vol.Optional(
                CONF_ASSISTANT_QUIET_END,
                default=default_quiet_end,
            ): str,
            vol.Optional("clear_paired_users", default=False): bool,
        })

        return self.async_show_form(
            step_id="init",
            data_schema=options_schema,
            description_placeholders={
                "bot_id": bot_id,
                "server_url": server_url,
                "users_count": str(users_count),
                "qr_image": f"![QR-Code]({local_url})" if local_url else "",
            },
        )
