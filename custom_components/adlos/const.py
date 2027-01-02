DOMAIN = "adlos"

DEFAULT_SERVER_URL = "https://your-pocketbase.example.com"
LEGACY_SERVER_HOSTS = ("pocket.nextbee.org",)
DEFAULT_BOT_NAME = "Home Assistant"

CONF_SERVER_URL = "server_url"
CONF_BOT_NAME = "bot_name"
CONF_BOT_ID = "bot_id"
CONF_PAIRED_USERS = "registered_users"
CONF_ROOM_ID = "room_id"
CONF_TARGET_CONTACTS = "target_contacts"
CONF_ENCRYPTION_KEY = "encryption_key"
CONF_NEWS_CATEGORIES = "news_categories"
CONF_NEWS_CUSTOM_FEEDS = "news_custom_feeds"
CONF_ASSISTANT_PERSON = "assistant_person_entity"
CONF_ASSISTANT_DESK_SENSOR = "assistant_desk_sensor"
CONF_ASSISTANT_WEATHER = "assistant_weather_entity"
CONF_ASSISTANT_CALENDAR = "assistant_calendar_entity"
CONF_ASSISTANT_TODO = "assistant_todo_entity"
CONF_ASSISTANT_STATUS_CAMERA = "assistant_status_camera"
CONF_ASSISTANT_CONVERSATION_AGENT = "assistant_conversation_agent"
CONF_ASSISTANT_QUIET_START = "assistant_quiet_start"
CONF_ASSISTANT_QUIET_END = "assistant_quiet_end"

# Backwards compatibility constants
CONF_URL = "url"
CONF_TOKEN = "token"
CONF_HA_URL = "ha_url"

EVENT_ADLOS_MESSAGE_RECEIVED = "adlos_message_received"
EVENT_ADLOS_HANDSHAKE_RECEIVED = "adlos_handshake_received"
EVENT_ADLOS_TASK_ACKNOWLEDGED = "adlos_task_acknowledged"

DEFAULT_QUIET_START = "22:30"
DEFAULT_QUIET_END = "07:00"

REMINDER_CONTEXTS = {
    "home": "Zu Hause",
    "desk": "Am Schreibtisch",
    "leaving": "Beim Verlassen des Hauses",
    "evening": "Am Abend",
}

DEFAULT_NEWS_CATEGORIES = ["deutschland", "welt", "technik"]

NEWS_CATEGORIES = {
    "eilmeldungen": {
        "label": "Top-Meldungen",
        "url": "https://www.tagesschau.de/xml/rss2/",
    },
    "deutschland": {
        "label": "Deutschland",
        "url": "https://www.tagesschau.de/inland/index~rss2.xml",
    },
    "welt": {
        "label": "Welt",
        "url": "https://www.tagesschau.de/ausland/index~rss2.xml",
    },
    "technik": {
        "label": "Technik",
        "url": "https://www.heise.de/rss/heise-top-atom.xml",
    },
    "wirtschaft": {
        "label": "Wirtschaft",
        "url": "https://www.tagesschau.de/wirtschaft/index~rss2.xml",
    },
    "wissenschaft": {
        "label": "Wissenschaft",
        "url": "https://www.tagesschau.de/wissen/index~rss2.xml",
    },
    "sport": {
        "label": "Sport",
        "url": "https://www.sportschau.de/index~rss2.xml",
    },
    "kultur": {
        "label": "Kultur",
        "url": "https://www.tagesschau.de/kultur/index~rss2.xml",
    },
}



