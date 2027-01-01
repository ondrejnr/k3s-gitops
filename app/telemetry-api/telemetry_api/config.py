import os


def env(name, default=None):
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"missing environment variable {name}")
    return value


MQTT_HOST = env("MQTT_HOST", "localhost")
MQTT_PORT = env("MQTT_PORT", "1883")
MQTT_TOPIC_PREFIX = env("MQTT_TOPIC_PREFIX", "lab/sensors")
SSE_HEARTBEAT = int(env("SSE_HEARTBEAT", "15"))


def db_conninfo():
    return {
        "host": env("DB_HOST"),
        "port": env("DB_PORT", "5432"),
        "dbname": env("DB_NAME", "telemetry"),
        "user": env("DB_USER", "telemetry"),
        "password": env("DB_PASSWORD"),
        "connect_timeout": 5,
    }
