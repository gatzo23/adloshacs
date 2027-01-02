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

# Backwards compatibility constants
CONF_URL = "url"
CONF_TOKEN = "token"
CONF_HA_URL = "ha_url"

EVENT_ADLOS_MESSAGE_RECEIVED = "adlos_message_received"
EVENT_ADLOS_HANDSHAKE_RECEIVED = "adlos_handshake_received"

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



